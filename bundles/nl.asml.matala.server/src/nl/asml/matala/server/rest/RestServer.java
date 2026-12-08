/*
 * Copyright (c) 2024, 2025 TNO-ESI
 *
 * See the NOTICE file(s) distributed with this work for additional
 * information regarding copyright ownership.
 *
 * This program and the accompanying materials are made available
 * under the terms of the MIT License which is available at
 * https://opensource.org/licenses/MIT
 *
 * SPDX-License-Identifier: MIT
 */
package nl.asml.matala.server.rest;

import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.TimeUnit;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import com.google.inject.Injector;
import com.google.inject.Key;
import com.google.inject.TypeLiteral;

import io.vertx.core.Vertx;
import io.vertx.core.http.HttpServer;
import io.vertx.ext.web.Router;
import nl.asml.matala.server.api.FileHandler;
import nl.asml.matala.server.api.FileServerApi;
import nl.asml.matala.server.api.GeneratorApi;
import nl.asml.matala.server.api.TypesApi;

/**
 * Vert.x-based REST server. This class only manages the server lifecycle; the
 * endpoints are provided by {@link RestModule}s ({@link FilesRestModule},
 * {@link GeneratorRestModule}, {@link TypesRestModule}).
 * Additional modules can be added with {@link #addModule(RestModule)} before
 * {@link #start()}.
 *
 * <p>LSP communication is handled separately by the existing
 * {@code WebSocketServerLauncher} on its own port — no bridging needed.
 *
 * <p>No authentication or authorization is required.
 * Path traversal attacks are prevented by validating paths cannot escape the root folder.
 */
public class RestServer {

    private static final Logger LOG = LoggerFactory.getLogger(RestServer.class);
    private static final int DEFAULT_PORT = 2112;

    private final Vertx vertx;
    private final int port;
    private final List<RestModule> modules = new ArrayList<>();

    private HttpServer httpServer;

    /**
     * Create a new REST server with a custom repository path.
     *
     * @param port the port to listen on
     * @param modelPath the root directory for file operations
     */
    public RestServer(int port, String modelPath, String tempPath, Injector injector) {
        this(port, modelPath, tempPath, null, null, injector);
    }

    /**
     * @param webPath    directory containing {@code status_report.html}, may be {@code null}
     * @param serverPath directory of the CPN server, may be {@code null}
     */
    public RestServer(int port, String modelPath, String tempPath, String webPath, String serverPath,
            Injector injector) {
        this.port = port > 0 ? port : DEFAULT_PORT;
        this.vertx = Vertx.vertx();

        Path temp = Path.of(tempPath);
        Path web = toAbsolutePath(webPath);
        Path server = toAbsolutePath(serverPath);

        FileServerApi fileServerApi = injector.getInstance(FileServerApi.class);
        fileServerApi.init(modelPath, injector.getInstance(Key.get(new TypeLiteral<List<FileHandler>>() {})));
        addModule(new FilesRestModule(fileServerApi));

        GeneratorApi generatorApi = injector.getInstance(GeneratorApi.class);
        if (generatorApi != null) {
            addModule(new GeneratorRestModule(generatorApi, temp, server, web));
        }
        TypesApi typesApi = injector.getInstance(TypesApi.class);
        if (typesApi != null) {
            addModule(new TypesRestModule(typesApi));
        }
    }

    /** Adds an endpoint module; must be called before {@link #start()}. */
    public RestServer addModule(RestModule module) {
        modules.add(module);
        return this;
    }

    private static Path toAbsolutePath(String path) {
        return path == null || path.isEmpty() ? null : Path.of(path).toAbsolutePath().normalize();
    }

    /**
     * Start the REST server and register all endpoints.
     * This method blocks until the server is listening or startup fails.
     *
     * @throws ServerStartupException if the server fails to start within the timeout period
     */
    public void start() throws ServerStartupException {
        CompletableFuture<Void> startupFuture = new CompletableFuture<>();
        Router router = Router.router(vertx);
        modules.forEach(module -> module.register(router));

        httpServer = vertx.createHttpServer();
        httpServer.requestHandler(router).listen(port, result -> {
            if (result.succeeded()) {
                LOG.info("REST Server started on port {}", port);
                startupFuture.complete(null);
            } else {
                String message = "Failed to start REST Server on port " + port + ": " + result.cause().getMessage();
                LOG.error(message, result.cause());
                startupFuture.completeExceptionally(result.cause());
            }
        });

        // Wait for server to start (5 second timeout)
        try {
            startupFuture.get(5, TimeUnit.SECONDS);
        } catch (Exception e) {
            stop(); // Clean up on failure
            throw new ServerStartupException("REST Server failed to start within timeout period", e);
        }
    }

    /**
     * Stop the REST server and release resources.
     */
    public void stop() {
        if (httpServer != null) {
            httpServer.close();
        }
        if (vertx != null) {
            vertx.close();
        }
    }

    /**
     * Exception thrown when the REST server fails to start.
     */
    public static class ServerStartupException extends Exception {
        private static final long serialVersionUID = 1L;

        public ServerStartupException(String message) {
            super(message);
        }

        public ServerStartupException(String message, Throwable cause) {
            super(message, cause);
        }
    }
}
