<?php
/**
 * Coverage Prepend — starts Xdebug coverage collection for each request.
 *
 * auto_prepend_file: executed before every PHP script.
 * Uses register_shutdown_function to collect coverage even when scripts
 * call exit()/die() (which skips auto_append_file).
 */

// Skip coverage collection for the coverage API itself
$uri = $_SERVER['REQUEST_URI'] ?? '';
if (strpos($uri, '/_coverage/') === 0) {
    return;
}

if (!function_exists('mergeBranchCoverage')) {
    function mergeBranchCoverage(array $existingBranch, array $branchData): array {
        foreach (['op_start', 'op_end', 'line_start', 'line_end'] as $key) {
            if (!isset($existingBranch[$key]) && isset($branchData[$key])) {
                $existingBranch[$key] = $branchData[$key];
            }
        }
        if (isset($branchData['out']) && !isset($existingBranch['out'])) {
            $existingBranch['out'] = $branchData['out'];
        }
        if (isset($branchData['hit'])) {
            $existingBranch['hit'] = ($existingBranch['hit'] ?? 0) + (is_numeric($branchData['hit']) ? $branchData['hit'] : 0);
        }
        if (isset($branchData['out_hit']) && is_array($branchData['out_hit'])) {
            $existingOut = isset($existingBranch['out_hit']) && is_array($existingBranch['out_hit'])
                ? $existingBranch['out_hit']
                : [];
            foreach ($branchData['out_hit'] as $idx => $hitCount) {
                $existingOut[$idx] = ($existingOut[$idx] ?? 0) + (is_numeric($hitCount) ? $hitCount : 0);
            }
            ksort($existingOut);
            $existingBranch['out_hit'] = $existingOut;
        }
        return $existingBranch;
    }
}

if (function_exists('xdebug_start_code_coverage')) {
    // Align with the working PHP coverage bootstrap used by other AUTs.
    // Prefer the richest Xdebug coverage mode available, including branch data.
    $flags = XDEBUG_CC_UNUSED | XDEBUG_CC_DEAD_CODE;
    if (defined('XDEBUG_CC_BRANCH_CHECK')) {
        $flags |= XDEBUG_CC_BRANCH_CHECK;
    }
    xdebug_start_code_coverage($flags);

    // Register shutdown function — runs even on exit()/die()
    register_shutdown_function(function() {
        if (!function_exists('xdebug_get_code_coverage')) {
            return;
        }

        $coverage = xdebug_get_code_coverage();
        xdebug_stop_code_coverage(false);

        if (empty($coverage)) {
            return;
        }

        $dataFile = '/tmp/php_coverage/cumulative.json';
        $lockFile = '/tmp/php_coverage/cumulative.lock';

        $fp = fopen($lockFile, 'c');
        if (!$fp || !flock($fp, LOCK_EX)) {
            return;
        }

        try {
            $existing = [];
            if (file_exists($dataFile)) {
                $raw = file_get_contents($dataFile);
                if ($raw) {
                    $existing = json_decode($raw, true) ?: [];
                }
            }

            foreach ($coverage as $file => $data) {
                if (!isset($existing[$file])) {
                    $existing[$file] = ['lines' => [], 'branches' => [], 'functions' => []];
                }
                // Handle both old format (flat line data) and new format (with 'lines'/'branches' keys)
                $lines = isset($data['lines']) ? $data['lines'] : (is_array($data) ? $data : []);
                $branches = isset($data['branches']) ? $data['branches'] : [];
                $functions = isset($data['functions']) ? $data['functions'] : [];

                // Merge line coverage
                foreach ($lines as $lineNo => $hitCount) {
                    if (!is_numeric($lineNo)) continue; // Skip non-line keys
                    if ($hitCount > 0) {
                        $existing[$file]['lines'][$lineNo] = ($existing[$file]['lines'][$lineNo] ?? 0) + $hitCount;
                    } elseif (!isset($existing[$file]['lines'][$lineNo])) {
                        $existing[$file]['lines'][$lineNo] = 0;
                    }
                }

                // Merge branch coverage
                foreach ($branches as $branchId => $branchData) {
                    if (!isset($existing[$file]['branches'][$branchId])) {
                        $existing[$file]['branches'][$branchId] = $branchData;
                    } else {
                        $existing[$file]['branches'][$branchId] = mergeBranchCoverage(
                            is_array($existing[$file]['branches'][$branchId]) ? $existing[$file]['branches'][$branchId] : [],
                            is_array($branchData) ? $branchData : []
                        );
                    }
                }

                foreach ($functions as $functionName => $functionData) {
                    if (!isset($existing[$file]['functions'][$functionName])) {
                        $existing[$file]['functions'][$functionName] = ['branches' => []];
                    }
                    $functionBranches = (is_array($functionData) && isset($functionData['branches']) && is_array($functionData['branches']))
                        ? $functionData['branches']
                        : [];
                    foreach ($functionBranches as $branchId => $branchData) {
                        if (!isset($existing[$file]['functions'][$functionName]['branches'][$branchId])) {
                            $existing[$file]['functions'][$functionName]['branches'][$branchId] = $branchData;
                        } else {
                            $existing[$file]['functions'][$functionName]['branches'][$branchId] = mergeBranchCoverage(
                                is_array($existing[$file]['functions'][$functionName]['branches'][$branchId])
                                    ? $existing[$file]['functions'][$functionName]['branches'][$branchId]
                                    : [],
                                is_array($branchData) ? $branchData : []
                            );
                        }
                    }
                }
            }

            file_put_contents($dataFile, json_encode($existing));
        } finally {
            flock($fp, LOCK_UN);
            fclose($fp);
        }
    });
}
