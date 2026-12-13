#ifdef HAVE_CONFIG_H
#include "config.h"
#endif

#include "php.h"
#include "php_ini.h"
#include "ext/standard/info.h"
#include "php_opcode_tracer.h"
#include "zend_execute.h"
#include "zend_vm.h"
#include "zend_vm_opcodes.h"
#include <limits.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifndef ZEND_VM_LAST_OPCODE
#define ZEND_VM_LAST_OPCODE 255
#endif

static FILE *trace_fp = NULL;
static char only_prefix[PATH_MAX] = {0};

/* --- runtime value capture (WC_TRACE_VALUES) --- */
static int cv_enabled = 0;
static int cv_sql_max = 400;
static int cv_arg_max = 120;
static int cv_out_max = 200;
static void (*cv_prev_execute_ex)(zend_execute_data *) = NULL;
static void (*cv_prev_execute_internal)(zend_execute_data *, zval *) = NULL;

static void cv_escape(const char *s, size_t len, char *out, size_t n)
{
    size_t i, u = 0;
    for (i = 0; i < len && u + 2 < n; i++) {
        unsigned char c = (unsigned char) s[i];
        if (c == '"' || c == '\\') { out[u++] = '\\'; out[u++] = (char) c; }
        else if (c == '\n' || c == '\r' || c == '\t') { out[u++] = ' '; }
        else if (c < 0x20 || c == 0x7f) { out[u++] = '.'; }
        else { out[u++] = (char) c; }
    }
    out[u] = '\0';
}

static void cv_render(zval *zv, char *out, size_t n, int max_value)
{
    if (!zv) { snprintf(out, n, "null"); return; }
    switch (Z_TYPE_P(zv)) {
    case IS_STRING: {
        char esc[2048];
        size_t len = Z_STRLEN_P(zv);
        size_t take = len < (size_t) max_value ? len : (size_t) max_value;
        cv_escape(Z_STRVAL_P(zv), take, esc, sizeof(esc));
        snprintf(out, n, "\"%s\"%s", esc, take < len ? "..." : "");
        break;
    }
    case IS_LONG: snprintf(out, n, "%ld", (long) Z_LVAL_P(zv)); break;
    case IS_DOUBLE: snprintf(out, n, "%.6g", (double) Z_DVAL_P(zv)); break;
    case IS_TRUE: snprintf(out, n, "true"); break;
    case IS_FALSE: snprintf(out, n, "false"); break;
    case IS_NULL: snprintf(out, n, "null"); break;
    case IS_ARRAY: snprintf(out, n, "array(%d)", zend_hash_num_elements(Z_ARRVAL_P(zv))); break;
    case IS_OBJECT: {
        zend_class_entry *ce = Z_OBJCE_P(zv);
        snprintf(out, n, "object(%s)", ce ? ZSTR_VAL(ce->name) : "?");
        break;
    }
    default: snprintf(out, n, "type(%d)", Z_TYPE_P(zv)); break;
    }
}

static int cv_site(zend_execute_data *callee, char *out, size_t n)
{
    zend_execute_data *prev = callee ? callee->prev_execute_data : NULL;
    if (prev && prev->func && ZEND_USER_CODE(prev->func->type) && prev->opline) {
        snprintf(out, n, "%s:%d", ZSTR_VAL(prev->func->op_array.filename), (int) prev->opline->lineno);
        return 1;
    }
    return 0;
}

static int cv_wanted_internal(const char *fn, const char *cls)
{
    static const char *wl[] = {
        "mysqli_query", "mysql_query", "pg_query", "pg_query_params",
        "mysqli_prepare", "mysqli_stmt_execute", "file_put_contents",
        "printf", "vprintf", "print_r", "var_dump",
        "htmlspecialchars", "htmlspecialchars_decode", "esc_html", "esc_attr",
        NULL
    };
    int i;
    if (!fn) return 0;
    if (cls && (strcmp(cls, "PDO") == 0 || strcmp(cls, "mysqli") == 0 ||
                strcmp(cls, "mysqli_stmt") == 0) &&
        (strcmp(fn, "query") == 0 || strcmp(fn, "prepare") == 0 ||
         strcmp(fn, "exec") == 0 || strcmp(fn, "execute") == 0)) {
        return 1;
    }
    for (i = 0; wl[i]; i++) {
        if (strcmp(fn, wl[i]) == 0) return 1;
    }
    return 0;
}

static int cv_is_sql_call(const char *fn, const char *cls)
{
    if (!fn) return 0;
    if (strcmp(fn, "mysqli_query") == 0 || strcmp(fn, "mysql_query") == 0 ||
        strcmp(fn, "pg_query") == 0 || strcmp(fn, "pg_query_params") == 0 ||
        strcmp(fn, "mysqli_prepare") == 0 || strcmp(fn, "mysqli_stmt_execute") == 0) {
        return 1;
    }
    if (cls && (strcmp(cls, "PDO") == 0 || strcmp(cls, "mysqli") == 0 ||
                strcmp(cls, "mysqli_stmt") == 0)) {
        return 1;
    }
    return 0;
}

static void cv_emit(zend_execute_data *frame, const char *fn, const char *cls, int is_ret, zval *ret)
{
    char site[PATH_MAX + 32];
    char buf[8192];
    size_t pos = 0;
    uint32_t argc, i;
    int max_value = cv_is_sql_call(fn, cls) ? cv_sql_max : cv_arg_max;

    if (!trace_fp || !cv_enabled || !fn) return;
    if (!cv_site(frame, site, sizeof(site))) return;
    pos += snprintf(buf + pos, sizeof(buf) - pos, "%s | callval=%s%s",
                    site, is_ret ? "ret:" : "call:", fn);
    if (!is_ret) {
        argc = ZEND_CALL_NUM_ARGS(frame);
        for (i = 0; i < argc && i < 8; i++) {
            zval *a = ZEND_CALL_ARG(frame, i + 1);
            char r[1200];
            cv_render(a, r, sizeof(r), max_value);
            if (pos >= sizeof(buf) - 8) break;
            pos += snprintf(buf + pos, sizeof(buf) - pos, " | arg%u=%s",
                            (unsigned) (i + 1), r);
        }
    } else if (ret) {
        char r[1200];
        cv_render(ret, r, sizeof(r), max_value);
        pos += snprintf(buf + pos, sizeof(buf) - pos, " | ret=%s", r);
    }
    fprintf(trace_fp, "%s\n", buf);
}

static void cv_execute_ex(zend_execute_data *execute_data)
{
    int is_user = execute_data && execute_data->func && ZEND_USER_CODE(execute_data->func->type);
    const char *fn = (is_user && execute_data->func->common.function_name)
        ? ZSTR_VAL(execute_data->func->common.function_name) : NULL;
    if (cv_enabled && fn) cv_emit(execute_data, fn, NULL, 0, NULL);
    if (cv_prev_execute_ex) cv_prev_execute_ex(execute_data);
    else execute_ex(execute_data);
    if (cv_enabled && fn && execute_data->return_value &&
        Z_TYPE_P(execute_data->return_value) != IS_UNDEF) {
        cv_emit(execute_data, fn, NULL, 1, execute_data->return_value);
    }
}

static void cv_execute_internal(zend_execute_data *execute_data, zval *return_value)
{
    const char *fn = NULL, *cls = NULL;
    int wanted = 0;
    if (execute_data && execute_data->func) {
        if (execute_data->func->common.function_name) {
            fn = ZSTR_VAL(execute_data->func->common.function_name);
        }
        if (execute_data->func->common.scope) {
            cls = ZSTR_VAL(execute_data->func->common.scope->name);
        }
        wanted = cv_wanted_internal(fn, cls);
    }
    if (cv_enabled && wanted) cv_emit(execute_data, fn, cls, 0, NULL);
    if (cv_prev_execute_internal) {
        cv_prev_execute_internal(execute_data, return_value);
    } else if (execute_data && execute_data->func) {
        execute_internal(execute_data, return_value);
    }
    if (cv_enabled && wanted && return_value &&
        Z_TYPE_P(return_value) != IS_UNDEF) {
        cv_emit(execute_data, fn, cls, 1, return_value);
    }
}
/* --- end runtime value capture --- */

static zend_always_inline bool opcode_tracer_is_jump_opcode(zend_uchar opcode)
{
    return opcode == ZEND_JMP || opcode == ZEND_JMPZ || opcode == ZEND_JMPNZ;
}

static zend_always_inline long opcode_tracer_get_jump_target(
    const zend_op *base_opcodes,
    const zend_op *opline,
    long opidx
)
{
#if ZEND_USE_ABS_JMP_ADDR
    if (base_opcodes && opline->op2.jmp_addr) {
        return (long)(opline->op2.jmp_addr - base_opcodes);
    }
    return -1;
#else
    (void) base_opcodes;
    return opidx + (long) opline->op2.jmp_offset + 1;
#endif
}

static int opcode_tracer_handler(zend_execute_data *execute_data)
{
    if (trace_fp && execute_data && execute_data->opline) {
        const zend_op *opline = execute_data->opline;
        const char *filename = NULL;
        const zend_op_array *op_array = NULL;
        
        if (execute_data && execute_data->func && ZEND_USER_CODE(execute_data->func->type)) {
            op_array = &execute_data->func->op_array;
            filename = ZSTR_VAL(op_array->filename);
        }
        
        if (filename) {
            char resolved_path[PATH_MAX];
            const char *path_out = filename;
            if (realpath(filename, resolved_path)) {
                path_out = resolved_path;
            }
            if (only_prefix[0]) {
                size_t L = strlen(only_prefix);
                if (strncmp(path_out, only_prefix, L) != 0) {
                    return ZEND_USER_OPCODE_DISPATCH;
                }
            }
            if (strstr(path_out, "php_ast_extractor.php") != NULL) {
                return ZEND_USER_OPCODE_DISPATCH;
            }
            const char *opname = zend_get_opcode_name(opline->opcode);
            long opidx = -1;
            long target_idx = -1;
            if (op_array && op_array->opcodes) {
                opidx = (long)(opline - op_array->opcodes);
            }
            char o1[128] = {0}, o2[128] = {0}, res[64] = {0};
            if (opline->op1_type == IS_CV) {
                int cv = opline->op1.var;
                if (op_array && op_array->vars && cv >= 0 && cv < (int) op_array->last_var) {
                    const char *vname = ZSTR_VAL(op_array->vars[cv]);
                    snprintf(o1, sizeof(o1), "CV:%s", vname ? vname : "");
                } else {
                    snprintf(o1, sizeof(o1), "CV:%d", cv);
                }
            } else if (opline->op1_type == IS_CONST) {
                snprintf(o1, sizeof(o1), "CONST:%u", (unsigned)opline->op1.constant);
            } else if (opline->op1_type == IS_TMP_VAR) {
                snprintf(o1, sizeof(o1), "TMP");
            } else if (opline->op1_type == IS_VAR) {
                snprintf(o1, sizeof(o1), "VAR");
            }
            if (opline->op2_type == IS_CV) {
                int cv = opline->op2.var;
                if (op_array && op_array->vars && cv >= 0 && cv < (int) op_array->last_var) {
                    const char *vname = ZSTR_VAL(op_array->vars[cv]);
                    snprintf(o2, sizeof(o2), "CV:%s", vname ? vname : "");
                } else {
                    snprintf(o2, sizeof(o2), "CV:%d", cv);
                }
            } else if (opline->op2_type == IS_CONST) {
                snprintf(o2, sizeof(o2), "CONST:%u", (unsigned)opline->op2.constant);
            } else if (opline->op2_type == IS_TMP_VAR) {
                snprintf(o2, sizeof(o2), "TMP");
            } else if (opline->op2_type == IS_VAR) {
                snprintf(o2, sizeof(o2), "VAR");
            }
            if (opline->result_type == IS_TMP_VAR) {
                snprintf(res, sizeof(res), "TMP");
            } else if (opline->result_type == IS_VAR) {
                snprintf(res, sizeof(res), "VAR");
            } else if (opline->result_type == IS_CV) {
                snprintf(res, sizeof(res), "CV");
            }
            const char *funcname = NULL;
            if (execute_data->func && execute_data->func->common.function_name) {
                funcname = ZSTR_VAL(execute_data->func->common.function_name);
            }
            int is_entry = (op_array && opline->lineno == (uint32_t) op_array->line_start);
            char cvmap_buf[1024]; cvmap_buf[0] = '\0';
            if (is_entry && op_array && op_array->vars && op_array->last_var > 0) {
                size_t n = (size_t) op_array->last_var;
                size_t pos = 0; pos += snprintf(cvmap_buf+pos, sizeof(cvmap_buf)-pos, "cvmap=");
                for (size_t i=0; i<n && pos < sizeof(cvmap_buf)-8; i++) {
                    const char *vn = ZSTR_VAL(op_array->vars[i]);
                    pos += snprintf(cvmap_buf+pos, sizeof(cvmap_buf)-pos, "%zu:%s%s", i, vn ? vn : "", (i+1<n?",":""));
                }
            }
            char branch_buf[128]; branch_buf[0] = '\0';
            if (opcode_tracer_is_jump_opcode(opline->opcode)) {
#if ZEND_USE_ABS_JMP_ADDR
                if (op_array && opidx >= 0) {
                    target_idx = opcode_tracer_get_jump_target(op_array->opcodes, opline, opidx);
                }
                if (target_idx >= 0) {
                    snprintf(branch_buf, sizeof(branch_buf), "branch=%s:%ld", opname ? opname : "", target_idx);
                }
#else
                long off = (long) opline->op2.jmp_offset;
                snprintf(branch_buf, sizeof(branch_buf), "branch=%s:%ld", opname ? opname : "", off);
                if (op_array && opidx >= 0) {
                    target_idx = opcode_tracer_get_jump_target(op_array->opcodes, opline, opidx);
                }
#endif
            }
            char ternary_buf[64]; ternary_buf[0] = '\0';
            if (opline->opcode == ZEND_QM_ASSIGN) {
                snprintf(ternary_buf, sizeof(ternary_buf), "ternary=QM_ASSIGN");
            }
            fprintf(trace_fp, "%s:%d | op=%s", path_out, opline->lineno, opname ? opname : "");
            if (opidx >= 0) fprintf(trace_fp, " | pc=%ld", opidx);
            if (o1[0]) fprintf(trace_fp, " | o1=%s", o1);
            if (o2[0]) fprintf(trace_fp, " | o2=%s", o2);
            if (res[0]) fprintf(trace_fp, " | res=%s", res);
            if (funcname) fprintf(trace_fp, " | func=%s", funcname);
            if (is_entry && funcname) fprintf(trace_fp, " | entry=%s", funcname);
            if (cvmap_buf[0]) fprintf(trace_fp, " | %s", cvmap_buf);
            if (branch_buf[0]) fprintf(trace_fp, " | %s", branch_buf);
            if (target_idx >= 0) fprintf(trace_fp, " | bpc=%ld", target_idx);
            if (ternary_buf[0]) fprintf(trace_fp, " | %s", ternary_buf);
            if (cv_enabled && (opline->opcode == ZEND_ECHO ||
                               opline->opcode == ZEND_EXIT)) {
                zval *cv_operand = NULL;
                char cv_out[1200];
                if (opline->op1_type == IS_CV || opline->op1_type == IS_TMP_VAR ||
                    opline->op1_type == IS_VAR) {
                    cv_operand = EX_VAR(opline->op1.var);
                } else if (opline->op1_type == IS_CONST) {
                    cv_operand = RT_CONSTANT(opline, opline->op1);
                }
                if (cv_operand) {
                    cv_render(cv_operand, cv_out, sizeof(cv_out), cv_out_max);
                    fprintf(trace_fp, " | out=%s", cv_out);
                }
            }
            fprintf(trace_fp, "\n");
        }
    }
    
    return ZEND_USER_OPCODE_DISPATCH;
}

PHP_MINIT_FUNCTION(opcode_tracer)
{
    char *trace_log = getenv("OPCODE_TRACE");
    if (trace_log) {
        trace_fp = fopen(trace_log, "w");
        if (trace_fp) {
            setbuf(trace_fp, NULL);
        }
    }
    {
        const char *v = getenv("WC_TRACE_VALUES");
        const char *m = getenv("WC_TRACE_VALUES_MAX");
        const char *s = getenv("WC_TRACE_VALUES_SQL_MAX");
        const char *o = getenv("WC_TRACE_VALUES_OUT_MAX");
        cv_enabled = !(v && strcmp(v, "0") == 0);
        if (m && atoi(m) > 0) cv_arg_max = atoi(m);
        if (s && atoi(s) > 0) cv_sql_max = atoi(s);
        if (o && atoi(o) > 0) cv_out_max = atoi(o);
    }
    if (cv_enabled && trace_fp) {
        cv_prev_execute_ex = zend_execute_ex;
        zend_execute_ex = cv_execute_ex;
        cv_prev_execute_internal = zend_execute_internal;
        zend_execute_internal = cv_execute_internal;
    }
    {
        char *p = getenv("OPCODE_TRACE_ONLY_PREFIX");
        if (p && *p) {
            strncpy(only_prefix, p, sizeof(only_prefix)-1);
            only_prefix[sizeof(only_prefix)-1] = '\0';
        }
    }
    
    /* Register handlers for all VM opcodes known by the current PHP build. */
    {
        zend_uchar i;
        for (i = 0; i <= ZEND_VM_LAST_OPCODE; i++) {
            zend_set_user_opcode_handler(i, opcode_tracer_handler);
        }
    }
    
    return SUCCESS;
}

PHP_MSHUTDOWN_FUNCTION(opcode_tracer)
{
    if (cv_prev_execute_ex) {
        zend_execute_ex = cv_prev_execute_ex;
        cv_prev_execute_ex = NULL;
    }
    if (cv_prev_execute_internal) {
        zend_execute_internal = cv_prev_execute_internal;
        cv_prev_execute_internal = NULL;
    }
    if (trace_fp) {
        fclose(trace_fp);
        trace_fp = NULL;
    }
    return SUCCESS;
}

PHP_MINFO_FUNCTION(opcode_tracer)
{
    php_info_print_table_start();
    php_info_print_table_header(2, "opcode_tracer support", "enabled");
    php_info_print_table_row(2, "Version", PHP_OPCODE_TRACER_VERSION);
    php_info_print_table_end();
}

const zend_function_entry opcode_tracer_functions[] = {
    PHP_FE_END
};

zend_module_entry opcode_tracer_module_entry = {
    STANDARD_MODULE_HEADER,
    "opcode_tracer",
    opcode_tracer_functions,
    PHP_MINIT(opcode_tracer),
    PHP_MSHUTDOWN(opcode_tracer),
    NULL,
    NULL,
    PHP_MINFO(opcode_tracer),
    PHP_OPCODE_TRACER_VERSION,
    STANDARD_MODULE_PROPERTIES
};

#ifdef COMPILE_DL_OPCODE_TRACER
ZEND_GET_MODULE(opcode_tracer)
#endif
