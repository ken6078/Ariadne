<?php
/**
 * Coverage Collector API — returns or resets cumulative coverage data.
 *
 * Accessed via:
 *   GET /_coverage/collector.php?action=object  → Istanbul-format coverage JSON
 *   GET /_coverage/collector.php?action=reset   → Reset coverage data
 *
 * This is called by the Python coverage adapter.
 */

header('Content-Type: application/json');

$action = $_GET['action'] ?? 'object';
$dataFile = '/tmp/php_coverage/cumulative.json';
$lockFile = '/tmp/php_coverage/cumulative.lock';

if ($action === 'reset') {
    @unlink($dataFile);
    echo json_encode(['status' => 'reset']);
    exit;
}

// action === 'object'
if (!file_exists($dataFile)) {
    echo '{}';
    exit;
}

$fp = fopen($lockFile, 'c');
if ($fp && flock($fp, LOCK_SH)) {
    $raw = file_get_contents($dataFile);
    flock($fp, LOCK_UN);
    fclose($fp);
    echo $raw ?: '{}';
} else {
    echo '{}';
}
