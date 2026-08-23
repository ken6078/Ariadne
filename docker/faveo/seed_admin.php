<?php
/**
 * Seed admin user for Faveo testing.
 * Run: php seed_admin.php
 */
try {
    $pdo = new PDO('mysql:host=faveo_mysql;dbname=faveo', 'root', 'secret');
    $pdo->setAttribute(PDO::ATTR_ERRMODE, PDO::ERRMODE_EXCEPTION);
    
    // Check if admin already exists
    $stmt = $pdo->prepare("SELECT id FROM users WHERE email = ?");
    $stmt->execute(['admin@faveo.com']);
    if ($stmt->fetch()) {
        echo "[seed] Admin user already exists\n";
        exit(0);
    }
    
    // bcrypt hash of 'password123' (standard Laravel test hash)
    $hash = '$2y$10$92IXUNpkjO0rOQ5byMi.Ye4oKoEa3Ro9llC/.og/at2.uheWG/igi';
    
    $sql = "INSERT INTO users (id, user_name, first_name, last_name, gender, email, ban, password, active, is_delete, ext, country_code, phone_number, mobile, agent_sign, account_type, account_status, assign_group, primary_dpt, agent_tzone, daylight_save, limit_access, directory_listing, vacation_mode, company, role, internal_note, profile_pic, remember_token, created_at, updated_at, user_language) VALUES (999, 'admin', 'Admin', 'User', 0, 'admin@faveo.com', 0, :hash, 1, 0, '', 0, '', NULL, '', '', '', 1, 1, '', '', '', '', '', '', 'admin', '', '', NULL, NOW(), NOW(), NULL)";
    
    $stmt = $pdo->prepare($sql);
    $stmt->execute(['hash' => $hash]);
    
    echo "[seed] Admin user seeded: admin@faveo.com / password123\n";
} catch (PDOException $e) {
    echo "[seed] Admin seeding failed: " . $e->getMessage() . "\n";
    exit(1);
}
