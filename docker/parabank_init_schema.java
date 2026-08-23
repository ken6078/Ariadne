import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.ResultSet;
import java.sql.Statement;
import java.util.ArrayList;
import java.util.List;

public class parabank_init_schema {
    private static final String JDBC_URL = System.getenv().getOrDefault(
        "PARABANK_JDBC_URL",
        "jdbc:hsqldb:hsql://127.0.0.1/parabank"
    );
    private static final String JDBC_USER = System.getenv().getOrDefault("PARABANK_JDBC_USER", "sa");
    private static final String JDBC_PASSWORD = System.getenv().getOrDefault("PARABANK_JDBC_PASSWORD", "");
    private static final Path CREATE_SQL = Path.of(
        "/usr/local/tomcat/webapps/parabank/WEB-INF/classes/com/parasoft/parabank/dao/jdbc/sql/create.sql"
    );
    private static final Path INSERT_SQL = Path.of(
        "/usr/local/tomcat/webapps/parabank/WEB-INF/classes/com/parasoft/parabank/dao/jdbc/sql/insert.sql"
    );

    public static void main(String[] args) throws Exception {
        Class.forName("org.hsqldb.jdbcDriver");
        try (Connection conn = DriverManager.getConnection(JDBC_URL, JDBC_USER, JDBC_PASSWORD)) {
            if (hasTable(conn, "PARAMETER") && hasTable(conn, "SEQUENCE")) {
                System.out.println("[AgentOccam] ParaBank schema already initialized");
                return;
            }
            executeSqlFile(conn, CREATE_SQL);
            executeSqlFile(conn, INSERT_SQL);
            if (!hasTable(conn, "PARAMETER") || !hasTable(conn, "SEQUENCE")) {
                throw new IllegalStateException("ParaBank schema initialization did not create expected tables");
            }
            System.out.println("[AgentOccam] ParaBank schema initialized");
        }
    }

    private static boolean hasTable(Connection conn, String tableName) throws Exception {
        try (ResultSet rs = conn.getMetaData().getTables(null, null, tableName, null)) {
            return rs.next();
        }
    }

    private static void executeSqlFile(Connection conn, Path path) throws Exception {
        String raw = Files.readString(path, StandardCharsets.UTF_8);
        List<String> statements = splitStatements(raw);
        try (Statement stmt = conn.createStatement()) {
            for (String sql : statements) {
                if (!sql.isBlank()) {
                    stmt.execute(sql);
                }
            }
        }
    }

    private static List<String> splitStatements(String raw) {
        List<String> lines = raw.lines()
            .filter(line -> !line.stripLeading().startsWith("--"))
            .toList();
        String normalized = String.join("\n", lines);
        String[] pieces = normalized.split(";");
        List<String> statements = new ArrayList<>();
        for (String piece : pieces) {
            String trimmed = piece.trim();
            if (!trimmed.isEmpty()) {
                statements.add(trimmed);
            }
        }
        return statements;
    }
}
