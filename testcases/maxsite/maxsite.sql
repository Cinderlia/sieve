-- MySQL dump 10.13  Distrib 5.7.41, for Linux (x86_64)
--
-- Host: localhost    Database: maxsite
-- ------------------------------------------------------
-- Server version	5.7.41-0ubuntu0.18.04.1

/*!40101 SET @OLD_CHARACTER_SET_CLIENT=@@CHARACTER_SET_CLIENT */;
/*!40101 SET @OLD_CHARACTER_SET_RESULTS=@@CHARACTER_SET_RESULTS */;
/*!40101 SET @OLD_COLLATION_CONNECTION=@@COLLATION_CONNECTION */;
/*!40101 SET NAMES utf8 */;
/*!40103 SET @OLD_TIME_ZONE=@@TIME_ZONE */;
/*!40103 SET TIME_ZONE='+00:00' */;
/*!40014 SET @OLD_UNIQUE_CHECKS=@@UNIQUE_CHECKS, UNIQUE_CHECKS=0 */;
/*!40014 SET @OLD_FOREIGN_KEY_CHECKS=@@FOREIGN_KEY_CHECKS, FOREIGN_KEY_CHECKS=0 */;
/*!40101 SET @OLD_SQL_MODE=@@SQL_MODE, SQL_MODE='NO_AUTO_VALUE_ON_ZERO' */;
/*!40111 SET @OLD_SQL_NOTES=@@SQL_NOTES, SQL_NOTES=0 */;

--
-- Table structure for table `mso_cat2obj`
--

DROP TABLE IF EXISTS `mso_cat2obj`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8 */;
CREATE TABLE `mso_cat2obj` (
  `cat2obj_id` bigint(20) NOT NULL AUTO_INCREMENT,
  `page_id` bigint(20) NOT NULL DEFAULT '0',
  `category_id` bigint(20) NOT NULL DEFAULT '0',
  `links_id` bigint(20) NOT NULL DEFAULT '0',
  PRIMARY KEY (`cat2obj_id`),
  KEY `category_id` (`category_id`),
  KEY `page_id` (`page_id`)
) ENGINE=InnoDB AUTO_INCREMENT=8 DEFAULT CHARSET=utf8;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Dumping data for table `mso_cat2obj`
--

LOCK TABLES `mso_cat2obj` WRITE;
/*!40000 ALTER TABLE `mso_cat2obj` DISABLE KEYS */;
INSERT INTO `mso_cat2obj` VALUES (1,1,1,0),(4,3,1,0),(7,4,1,0);
/*!40000 ALTER TABLE `mso_cat2obj` ENABLE KEYS */;
UNLOCK TABLES;

--
-- Table structure for table `mso_category`
--

DROP TABLE IF EXISTS `mso_category`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8 */;
CREATE TABLE `mso_category` (
  `category_id` bigint(20) NOT NULL AUTO_INCREMENT,
  `category_id_parent` bigint(20) NOT NULL DEFAULT '0',
  `category_type` enum('page','links') NOT NULL DEFAULT 'page',
  `category_name` varchar(255) DEFAULT '',
  `category_desc` longtext,
  `category_slug` varchar(255) DEFAULT '',
  `category_menu_order` bigint(20) NOT NULL DEFAULT '0',
  PRIMARY KEY (`category_id`),
  KEY `category_slug` (`category_slug`),
  KEY `category_id_parent` (`category_id_parent`)
) ENGINE=InnoDB AUTO_INCREMENT=2 DEFAULT CHARSET=utf8;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Dumping data for table `mso_category`
--

LOCK TABLES `mso_category` WRITE;
/*!40000 ALTER TABLE `mso_category` DISABLE KEYS */;
INSERT INTO `mso_category` VALUES (1,0,'page','1998-10-11','Witcher','127001',9223372036854775807);
/*!40000 ALTER TABLE `mso_category` ENABLE KEYS */;
UNLOCK TABLES;

--
-- Table structure for table `mso_comments`
--

DROP TABLE IF EXISTS `mso_comments`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8 */;
CREATE TABLE `mso_comments` (
  `comments_id` bigint(20) NOT NULL AUTO_INCREMENT,
  `comments_page_id` bigint(20) NOT NULL DEFAULT '0',
  `comments_parent_id` bigint(20) NOT NULL DEFAULT '0',
  `comments_users_id` bigint(20) NOT NULL DEFAULT '0',
  `comments_comusers_id` bigint(20) NOT NULL DEFAULT '0',
  `comments_author_name` varchar(255) NOT NULL DEFAULT '',
  `comments_author_ip` varchar(100) NOT NULL DEFAULT '',
  `comments_date` datetime NOT NULL DEFAULT '2008-01-01 00:00:00',
  `comments_content` longtext,
  `comments_rating` bigint(20) NOT NULL DEFAULT '0',
  `comments_approved` bigint(20) NOT NULL DEFAULT '0',
  `comments_type` varchar(50) NOT NULL DEFAULT '',
  PRIMARY KEY (`comments_id`),
  KEY `comments_page_id` (`comments_page_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Dumping data for table `mso_comments`
--

LOCK TABLES `mso_comments` WRITE;
/*!40000 ALTER TABLE `mso_comments` DISABLE KEYS */;
/*!40000 ALTER TABLE `mso_comments` ENABLE KEYS */;
UNLOCK TABLES;

--
-- Table structure for table `mso_comusers`
--

DROP TABLE IF EXISTS `mso_comusers`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8 */;
CREATE TABLE `mso_comusers` (
  `comusers_id` bigint(20) NOT NULL AUTO_INCREMENT,
  `comusers_email` varchar(255) DEFAULT '',
  `comusers_password` varchar(255) DEFAULT '',
  `comusers_nik` varchar(255) DEFAULT '',
  `comusers_allow_publish` enum('0','1') NOT NULL DEFAULT '0',
  `comusers_count_comments` bigint(20) NOT NULL DEFAULT '0',
  `comusers_icq` varchar(255) DEFAULT '',
  `comusers_url` varchar(255) DEFAULT '',
  `comusers_msn` varchar(255) DEFAULT '',
  `comusers_jaber` varchar(255) DEFAULT '',
  `comusers_skype` varchar(255) DEFAULT '',
  `comusers_date_registr` datetime NOT NULL DEFAULT '2008-01-01 00:00:00',
  `comusers_last_visit` datetime NOT NULL DEFAULT '2008-01-01 00:00:00',
  `comusers_date_birth` datetime NOT NULL DEFAULT '1970-01-01 00:00:00',
  `comusers_avatar_url` varchar(255) DEFAULT '',
  `comusers_description` longtext,
  `comusers_ip_register` varchar(50) DEFAULT '',
  `comusers_language` varchar(5) DEFAULT 'ru',
  `comusers_skins` varchar(255) DEFAULT '',
  `comusers_notify` enum('0','1') NOT NULL DEFAULT '1',
  `comusers_admin_note` longtext,
  `comusers_activate_string` varchar(255) DEFAULT '',
  `comusers_activate_key` varchar(255) DEFAULT '',
  PRIMARY KEY (`comusers_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Dumping data for table `mso_comusers`
--

LOCK TABLES `mso_comusers` WRITE;
/*!40000 ALTER TABLE `mso_comusers` DISABLE KEYS */;
/*!40000 ALTER TABLE `mso_comusers` ENABLE KEYS */;
UNLOCK TABLES;

--
-- Table structure for table `mso_groups`
--

DROP TABLE IF EXISTS `mso_groups`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8 */;
CREATE TABLE `mso_groups` (
  `groups_id` bigint(20) NOT NULL AUTO_INCREMENT,
  `groups_name` varchar(255) NOT NULL DEFAULT 'groups',
  `groups_rules` longtext,
  PRIMARY KEY (`groups_id`)
) ENGINE=InnoDB AUTO_INCREMENT=3 DEFAULT CHARSET=utf8;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Dumping data for table `mso_groups`
--

LOCK TABLES `mso_groups` WRITE;
/*!40000 ALTER TABLE `mso_groups` DISABLE KEYS */;
INSERT INTO `mso_groups` VALUES (1,'admins',NULL),(2,'users',NULL);
/*!40000 ALTER TABLE `mso_groups` ENABLE KEYS */;
UNLOCK TABLES;

--
-- Table structure for table `mso_meta`
--

DROP TABLE IF EXISTS `mso_meta`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8 */;
CREATE TABLE `mso_meta` (
  `meta_id` bigint(20) NOT NULL AUTO_INCREMENT,
  `meta_key` varchar(255) DEFAULT NULL,
  `meta_id_obj` bigint(20) NOT NULL DEFAULT '0',
  `meta_table` varchar(255) DEFAULT '',
  `meta_value` longtext,
  `meta_desc` longtext,
  `meta_menu_order` bigint(20) NOT NULL DEFAULT '0',
  `meta_slug` varchar(255) DEFAULT NULL,
  PRIMARY KEY (`meta_id`),
  KEY `meta_key` (`meta_key`),
  KEY `meta_table` (`meta_table`),
  KEY `meta_id_obj` (`meta_id_obj`),
  KEY `meta_value` (`meta_value`(256))
) ENGINE=InnoDB AUTO_INCREMENT=12 DEFAULT CHARSET=utf8;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Dumping data for table `mso_meta`
--

LOCK TABLES `mso_meta` WRITE;
/*!40000 ALTER TABLE `mso_meta` DISABLE KEYS */;
INSERT INTO `mso_meta` VALUES (1,'title',3,'page','sym and fuzz test','',0,''),(2,'parser_content',3,'page','none','',0,''),(3,'page_css_profiles',3,'page','none','',0,''),(4,'show_page_other_pages',3,'page','1','',0,''),(5,'title',4,'page','test','',0,''),(6,'parser_content',4,'page','none','',0,''),(7,'page_css_profiles',4,'page','none','',0,''),(8,'show_page_other_pages',4,'page','1','',0,''),(9,'image-for-bg',1,'category','127.0.0.1','',0,''),(10,'mytitle',1,'category','2','',0,''),(11,'mydescription',1,'category','127.0.0.1','',0,'');
/*!40000 ALTER TABLE `mso_meta` ENABLE KEYS */;
UNLOCK TABLES;

--
-- Table structure for table `mso_options`
--

DROP TABLE IF EXISTS `mso_options`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8 */;
CREATE TABLE `mso_options` (
  `options_id` bigint(20) NOT NULL AUTO_INCREMENT,
  `options_key` varchar(255) NOT NULL DEFAULT '',
  `options_value` longtext,
  `options_type` varchar(255) DEFAULT 'general',
  PRIMARY KEY (`options_id`),
  KEY `options_key` (`options_key`),
  KEY `options_type` (`options_type`)
) ENGINE=InnoDB AUTO_INCREMENT=15 DEFAULT CHARSET=utf8;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Dumping data for table `mso_options`
--

LOCK TABLES `mso_options` WRITE;
/*!40000 ALTER TABLE `mso_options` DISABLE KEYS */;
INSERT INTO `mso_options` VALUES (1,'admin_nick','admin','general'),(2,'admin_email','admin@admin.admin','general'),(3,'name_site','maxsite_test','general'),(4,'title','maxsite_test','general'),(5,'template','default','general'),(6,'default_profiles','_serialize_a:1:{i:0;s:21:\"fontawesome5-lazy.css\";}','default'),(7,'fonts_template','_serialize_a:2:{i:0;s:12:\"opensans.css\";i:1;s:14:\"robotoslab.css\";}','default'),(8,'menu_template','menu1alt.css','default'),(9,'header_component1','header11','default'),(10,'footer_component2','footer-copy-stat','default'),(11,'file1_use_tmpl','1','default'),(12,'file2_use_tmpl','1','default'),(13,'template_set_component_options','1','default'),(14,'groups_allow','_serialize_a:29:{s:15:\"new_module_edit\";s:37:\"Админ-доступ к new_module\";s:16:\"edit_users_group\";s:82:\"Разрешить изменять группу другим участникам\";s:21:\"edit_users_admin_note\";s:69:\"Разрешить изменять примечание админа\";s:16:\"edit_other_users\";s:99:\"Разрешить изменять анкетные данные других участников\";s:15:\"edit_self_users\";s:74:\"Разрешить изменять свои анкетные данные\";s:19:\"edit_users_password\";s:82:\"Разрешить изменять пароль других участников\";s:18:\"edit_add_new_users\";s:75:\"Разрешить добавлять новых пользователей\";s:17:\"edit_delete_users\";s:60:\"Разрешить удалять пользователей\";s:16:\"edit_page_author\";s:44:\"Разрешить менять автора\";s:17:\"admin_users_group\";s:71:\"Админ-доступ к «Группам и разрешениям»\";s:17:\"admin_users_users\";s:70:\"Админ-доступ к «Список пользователей»\";s:13:\"admin_plugins\";s:47:\"Админ-доступ к «Плагинам»\";s:9:\"admin_cat\";s:45:\"Админ-доступ к «Рубрики»\";s:13:\"admin_options\";s:49:\"Админ-доступ к «Настройки»\";s:10:\"admin_page\";s:60:\"Админ-доступ к «Страницы-список»\";s:14:\"admin_page_new\";s:62:\"Админ-доступ к «Создание страниц»\";s:18:\"admin_page_publish\";s:114:\"Разрешить сразу публиковать записи. Иначе только как черновик\";s:17:\"admin_page_delete\";s:50:\"Разрешить удалять страницы\";s:15:\"admin_page_edit\";s:74:\"Админ-доступ к «Редактирование страниц»\";s:21:\"admin_page_edit_other\";s:81:\"Админ-доступ к редактированию чужих страниц\";s:14:\"admin_sidebars\";s:66:\"Админ-доступ к настройкам сайдбаров\";s:14:\"admin_comments\";s:70:\"Админ-доступ к просмотру комментариев\";s:19:\"admin_comments_edit\";s:80:\"Админ-доступ к редактированию комментариев\";s:14:\"admin_comusers\";s:57:\"Админ-доступ к «Комментаторам»\";s:10:\"admin_home\";s:71:\"Разрешить просмотр информации Консоли\";s:12:\"editor_files\";s:66:\"Разрешить доступ к редактору файлов\";s:22:\"template_options_admin\";s:51:\"Доступ к настройкам шаблона\";s:11:\"admin_files\";s:76:\"Админ-доступ к файлам (загрузка, просмотр)\";s:20:\"admin_plugin_options\";s:83:\"Админ-доступ к редактированию опций плагинов\";}','general');
/*!40000 ALTER TABLE `mso_options` ENABLE KEYS */;
UNLOCK TABLES;

--
-- Table structure for table `mso_page`
--

DROP TABLE IF EXISTS `mso_page`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8 */;
CREATE TABLE `mso_page` (
  `page_id` bigint(20) NOT NULL AUTO_INCREMENT,
  `page_type_id` bigint(20) NOT NULL DEFAULT '1',
  `page_id_parent` bigint(20) NOT NULL DEFAULT '0',
  `page_id_autor` bigint(20) NOT NULL DEFAULT '1',
  `page_title` varchar(255) DEFAULT 'no-title',
  `page_content` longtext,
  `page_content2` longtext,
  `page_date_publish` datetime NOT NULL DEFAULT '2008-01-01 00:00:00',
  `page_date_dead` datetime NOT NULL DEFAULT '2008-01-01 00:00:00',
  `page_last_modified` datetime NOT NULL DEFAULT '2008-01-01 00:00:00',
  `page_status` enum('publish','draft','private') NOT NULL DEFAULT 'publish',
  `page_menu_order` bigint(20) NOT NULL DEFAULT '0',
  `page_slug` varchar(255) DEFAULT '',
  `page_view_count` bigint(20) NOT NULL DEFAULT '0',
  `page_rating` bigint(20) NOT NULL DEFAULT '0',
  `page_rating_count` bigint(20) NOT NULL DEFAULT '0',
  `page_password` varchar(255) DEFAULT '',
  `page_comment_allow` bigint(20) NOT NULL DEFAULT '1',
  `page_ping_allow` bigint(20) NOT NULL DEFAULT '1',
  `page_feed_allow` bigint(20) NOT NULL DEFAULT '1',
  `page_min_user_level` bigint(20) NOT NULL DEFAULT '0',
  `page_allow_group` bigint(20) NOT NULL DEFAULT '0',
  `page_lang` varchar(255) DEFAULT '',
  PRIMARY KEY (`page_id`),
  KEY `page_type_id` (`page_type_id`),
  KEY `page_date_publish` (`page_date_publish`),
  KEY `page_menu_order` (`page_menu_order`),
  KEY `page_rating` (`page_rating`),
  KEY `page_view_count` (`page_view_count`),
  KEY `page_id_autor` (`page_id_autor`)
) ENGINE=InnoDB AUTO_INCREMENT=5 DEFAULT CHARSET=utf8;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Dumping data for table `mso_page`
--

LOCK TABLES `mso_page` WRITE;
/*!40000 ALTER TABLE `mso_page` DISABLE KEYS */;
INSERT INTO `mso_page` VALUES (1,1,0,1,'Hello World!','This is your first post. You can edit or delete it via the admin panel.',NULL,'2026-04-24 19:01:14','2008-01-01 00:00:00','2026-04-24 19:01:14','publish',0,'hello',97,0,0,'',1,1,1,0,0,''),(2,2,0,1,'About the site','On this page you can write about your site.',NULL,'2026-04-24 19:01:14','2008-01-01 00:00:00','2026-04-24 19:01:14','publish',0,'about',95,0,0,'',1,1,1,0,0,''),(3,1,0,1,'test1','testtest\r\nadmintest',NULL,'2026-04-30 06:21:34','2008-01-01 00:00:00','2026-04-30 06:21:53','publish',0,'test1',94,0,0,'',1,0,1,0,0,''),(4,1,0,1,'test2','test',NULL,'2026-04-30 06:22:32','2008-01-01 00:00:00','2026-04-30 06:22:42','publish',0,'test2',100,0,0,'',1,0,1,0,0,'');
/*!40000 ALTER TABLE `mso_page` ENABLE KEYS */;
UNLOCK TABLES;

--
-- Table structure for table `mso_page_type`
--

DROP TABLE IF EXISTS `mso_page_type`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8 */;
CREATE TABLE `mso_page_type` (
  `page_type_id` bigint(20) NOT NULL AUTO_INCREMENT,
  `page_type_name` varchar(255) NOT NULL,
  `page_type_desc` longtext,
  PRIMARY KEY (`page_type_id`)
) ENGINE=InnoDB AUTO_INCREMENT=3 DEFAULT CHARSET=utf8;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Dumping data for table `mso_page_type`
--

LOCK TABLES `mso_page_type` WRITE;
/*!40000 ALTER TABLE `mso_page_type` DISABLE KEYS */;
INSERT INTO `mso_page_type` VALUES (1,'blog','Entries for the blog'),(2,'static','Static page');
/*!40000 ALTER TABLE `mso_page_type` ENABLE KEYS */;
UNLOCK TABLES;

--
-- Table structure for table `mso_users`
--

DROP TABLE IF EXISTS `mso_users`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8 */;
CREATE TABLE `mso_users` (
  `users_id` bigint(20) NOT NULL AUTO_INCREMENT,
  `users_login` varchar(255) DEFAULT '',
  `users_password` varchar(255) DEFAULT '',
  `users_levels_id` bigint(20) NOT NULL DEFAULT '1',
  `users_groups_id` bigint(20) NOT NULL DEFAULT '2',
  `users_first_name` varchar(255) DEFAULT '',
  `users_last_name` varchar(255) DEFAULT '',
  `users_nik` varchar(255) DEFAULT '',
  `users_count_comments` bigint(20) NOT NULL DEFAULT '0',
  `users_icq` varchar(255) DEFAULT '',
  `users_email` varchar(255) DEFAULT '',
  `users_url` varchar(255) DEFAULT '',
  `users_msn` varchar(255) DEFAULT '',
  `users_jaber` varchar(255) DEFAULT '',
  `users_skype` varchar(255) DEFAULT '',
  `users_date_registr` datetime NOT NULL DEFAULT '2008-01-01 00:00:00',
  `users_date_birth` datetime NOT NULL DEFAULT '1970-01-01 00:00:00',
  `users_last_visit` datetime NOT NULL DEFAULT '2008-01-01 00:00:00',
  `users_avatar_url` varchar(255) DEFAULT '',
  `users_description` longtext,
  `users_ip_register` varchar(50) DEFAULT '',
  `users_show_smiles` enum('0','1') NOT NULL DEFAULT '1',
  `users_show_wis_editor` enum('0','1') NOT NULL DEFAULT '1',
  `users_time_zone` bigint(20) NOT NULL DEFAULT '7200',
  `users_language` varchar(5) DEFAULT 'ru',
  `users_skins` varchar(255) DEFAULT '',
  `users_notify` enum('0','1') NOT NULL DEFAULT '0',
  `users_admin_note` longtext,
  `users_activate_string` varchar(255) DEFAULT '',
  `users_activate_key` varchar(255) DEFAULT '',
  `users_rules` longtext,
  PRIMARY KEY (`users_id`)
) ENGINE=InnoDB AUTO_INCREMENT=2 DEFAULT CHARSET=utf8;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Dumping data for table `mso_users`
--

LOCK TABLES `mso_users` WRITE;
/*!40000 ALTER TABLE `mso_users` DISABLE KEYS */;
INSERT INTO `mso_users` VALUES (1,'admin','3c9c84c757f8ffef7a2941a7a80eb095',10,1,'','','admin',0,'','admin@admin.admin','','','','','2026-04-24 19:01:14','1970-01-01 00:00:00','2026-12-07 03:59:38','',NULL,'10.201.100.231','1','1',7200,'ru','','0',NULL,'','',NULL);
/*!40000 ALTER TABLE `mso_users` ENABLE KEYS */;
UNLOCK TABLES;
/*!40103 SET TIME_ZONE=@OLD_TIME_ZONE */;

/*!40101 SET SQL_MODE=@OLD_SQL_MODE */;
/*!40014 SET FOREIGN_KEY_CHECKS=@OLD_FOREIGN_KEY_CHECKS */;
/*!40014 SET UNIQUE_CHECKS=@OLD_UNIQUE_CHECKS */;
/*!40101 SET CHARACTER_SET_CLIENT=@OLD_CHARACTER_SET_CLIENT */;
/*!40101 SET CHARACTER_SET_RESULTS=@OLD_CHARACTER_SET_RESULTS */;
/*!40101 SET COLLATION_CONNECTION=@OLD_COLLATION_CONNECTION */;
/*!40111 SET SQL_NOTES=@OLD_SQL_NOTES */;

-- Dump completed on 2026-12-07  3:59:54
