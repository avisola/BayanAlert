import com.sun.net.httpserver.HttpServer;
import com.sun.net.httpserver.HttpHandler;
import com.sun.net.httpserver.HttpExchange;

import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.time.LocalTime;
import java.time.format.DateTimeFormatter;

/**
 * BayanAlert - Lightweight Test Backend (Java 21 standalone runner)
 * Zero installation needed - runs directly via: java server/MockAlertServer.java
 */
public class MockAlertServer {

    private static final int PORT = 5000;
    private static final DateTimeFormatter TIME_FMT = DateTimeFormatter.ofPattern("HH:mm:ss");

    public static void main(String[] args) throws IOException {
        HttpServer server = HttpServer.create(new InetSocketAddress(PORT), 0);

        // GET /api/status or /
        server.createContext("/api/status", new StatusHandler());
        server.createContext("/", new StatusHandler());

        // POST /api/register_token
        server.createContext("/api/register_token", new RegisterTokenHandler());

        // POST /api/ack
        server.createContext("/api/ack", new AckHandler());

        server.setExecutor(null);
        server.start();

        System.out.println("===============================================================");
        System.out.println(" BayanAlert - Minimal Test Backend (Java)");
        System.out.println(" Server running on http://localhost:" + PORT);
        System.out.println(" (For Android Emulator, use: http://10.0.2.2:" + PORT + ")");
        System.out.println(" Ready to receive Token Sync and ACK from Android app.");
        System.out.println("===============================================================");
    }

    private static void sendResponse(HttpExchange exchange, int statusCode, String responseJson) throws IOException {
        byte[] bytes = responseJson.getBytes(StandardCharsets.UTF_8);
        exchange.getResponseHeaders().set("Content-Type", "application/json");
        exchange.getResponseHeaders().set("Access-Control-Allow-Origin", "*");
        exchange.getResponseHeaders().set("Access-Control-Allow-Methods", "GET, POST, OPTIONS");
        exchange.getResponseHeaders().set("Access-Control-Allow-Headers", "Content-Type");

        if ("OPTIONS".equalsIgnoreCase(exchange.getRequestMethod())) {
            exchange.sendResponseHeaders(200, -1);
            return;
        }

        exchange.sendResponseHeaders(statusCode, bytes.length);
        try (OutputStream os = exchange.getResponseBody()) {
            os.write(bytes);
        }
    }

    private static String readBody(HttpExchange exchange) throws IOException {
        try (InputStream is = exchange.getRequestBody()) {
            return new String(is.readAllBytes(), StandardCharsets.UTF_8);
        }
    }

    static class StatusHandler implements HttpHandler {
        @Override
        public void handle(HttpExchange exchange) throws IOException {
            String json = "{\"status\":\"ONLINE\",\"server\":\"BayanAlert Java Test Server\",\"water_level\":0.25,\"flood_level\":\"NORMAL\"}";
            sendResponse(exchange, 200, json);
        }
    }

    static class RegisterTokenHandler implements HttpHandler {
        @Override
        public void handle(HttpExchange exchange) throws IOException {
            if ("POST".equalsIgnoreCase(exchange.getRequestMethod())) {
                String body = readBody(exchange);
                String now = LocalTime.now().format(TIME_FMT);
                System.out.println("[" + now + "] [BACKEND TEST] Token Registration Received: " + body);
                sendResponse(exchange, 200, "{\"status\":\"registered\",\"timestamp\":\"" + now + "\"}");
            } else {
                sendResponse(exchange, 200, "{\"status\":\"ok\"}");
            }
        }
    }

    static class AckHandler implements HttpHandler {
        @Override
        public void handle(HttpExchange exchange) throws IOException {
            if ("POST".equalsIgnoreCase(exchange.getRequestMethod())) {
                String body = readBody(exchange);
                String now = LocalTime.now().format(TIME_FMT);

                System.out.println();
                System.out.println("===============================================================");
                System.out.println("[" + now + "] [BACKEND TEST] >>> ACK RECEIVED from Android Resident App!");
                System.out.println("Payload: " + body);
                System.out.println(">>> Resident confirmed SAFE! 15s SMS Fallback Timer CANCELLED.");
                System.out.println("===============================================================");
                System.out.println();

                sendResponse(exchange, 200, "{\"status\":\"ack_confirmed\",\"timestamp\":\"" + now + "\"}");
            } else {
                sendResponse(exchange, 200, "{\"status\":\"ok\"}");
            }
        }
    }
}
