<?php
// XVWA configuration for the Sieve testcase image.
// The application lives in /app/xvwa and is served at http://127.0.0.1/xvwa/.
$XVWA_WEBROOT = "";
$host = "127.0.0.1";
$dbname = "xvwa";
$user = "xvwa";
$pass = "xvwa";

$conn = new mysqli($host, $user, $pass, $dbname);
$conn1 = new PDO("mysql:host=$host;dbname=$dbname", $user, $pass);
$conn1->setAttribute(PDO::ATTR_ERRMODE, PDO::ERRMODE_EXCEPTION);
?>
