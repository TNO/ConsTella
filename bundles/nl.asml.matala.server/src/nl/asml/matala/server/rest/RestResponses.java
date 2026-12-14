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

import java.io.IOException;
import java.nio.file.Files;
import java.util.List;
import java.util.concurrent.Callable;
import java.util.function.Consumer;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;

import io.vertx.ext.web.RoutingContext;
import nl.asml.matala.server.api.FileWriteResult;
import nl.asml.matala.server.api.GeneratorApi.GenerationResult;
import nl.asml.matala.server.api.ServerApiException;

/** Response and parameter helpers shared by the {@link RestModule}s. */
public final class RestResponses {
    private static final Logger LOG = LoggerFactory.getLogger(RestResponses.class);

    private RestResponses() {
    }

    public static void sendJson(RoutingContext ctx, int statusCode, String json) {
        ctx.response()
            .setStatusCode(statusCode)
            .putHeader("Content-Type", "application/json")
            .end(json);
    }

    public static void sendError(RoutingContext ctx, int statusCode, String message) {
        var json = new JsonObject();
        json.addProperty("error", message);
        sendJson(ctx, statusCode, json.toString());
    }

    public static void sendWriteResult(RoutingContext ctx, int statusCode, FileWriteResult result) {
        var json = new JsonObject();
        json.addProperty("path", result.path());
        json.addProperty("message", result.message());
        json.addProperty("success", result.success());
        sendJson(ctx, statusCode, json.toString());
    }

    /** Reports a failure of a request handler: API errors as-is, anything else as a logged 500. */
    public static void sendFailure(RoutingContext ctx, Logger log, String operation, Throwable t) {
        if (t instanceof ServerApiException e) {
            sendError(ctx, e.statusCode, e.getMessage());
        } else {
            log.error("Error handling {}: {}", operation, t.getMessage(), t);
            sendError(ctx, 500, "Internal server error");
        }
    }

    /**
     * Runs a (potentially long) task on a worker thread (unordered) to keep the event loop free. Failures are
     * reported with {@link #sendFailure}, the result is handed to {@code onSuccess}.
     */
    public static <T> void executeBlocking(RoutingContext ctx, Logger log, String operation, Callable<T> task,
            Consumer<T> onSuccess) {
        ctx.vertx().<T>executeBlocking(promise -> {
            try {
                promise.complete(task.call());
            } catch (Exception e) {
                promise.fail(e);
            }
        }, false, ar -> {
            if (ar.succeeded()) {
                onSuccess.accept(ar.result());
            } else {
                sendFailure(ctx, log, operation, ar.cause());
            }
        });
    }

    /**
     * Sends the result of a generation: the zip archive when available (status 200), otherwise a JSON
     * {@code {"response": {uuid, message, returncode, stdout, stderr, cliargs}}} with status 200 on success and
     * 400 on failure.
     */
    public static void sendGenerationResult(RoutingContext ctx, String uuid, GenerationResult result) {
        if (result.zip() != null) {
            // Stream the file to the client instead of loading it in memory, delete it when done
            var zip = result.zip();
            ctx.response()
                .setStatusCode(200)
                .putHeader("Content-Type", "application/zip")
                .putHeader("Content-Disposition", "attachment; filename=\"" + result.fileName() + "\"")
                .sendFile(zip.toString(), done -> {
                    try {
                        Files.deleteIfExists(zip);
                    } catch (IOException e) {
                        LOG.warn("Could not delete {}", zip);
                    }
                });
            return;
        }
        var body = new JsonObject();
        body.addProperty("uuid", uuid);
        body.addProperty("message", result.message());
        body.addProperty("returncode", result.returnCode());
        body.addProperty("stdout", result.stdout());
        body.addProperty("stderr", result.stderr());
        var args = new JsonObject();
        result.cliArgs().forEach((k, v) -> {
            if (v instanceof Number n) {
                args.addProperty(k, n);
            } else {
                args.addProperty(k, String.valueOf(v));
            }
        });
        body.add("cliargs", args);
        var json = new JsonObject();
        json.add("response", body);
        sendJson(ctx, result.success() ? 200 : 400, json.toString());
    }

    /** @return the non-empty parameter, or {@code null} after a 400 response was sent */
    public static String requiredParam(RoutingContext ctx, String name) {
        String value = ctx.request().getParam(name);
        if (value == null || value.isEmpty()) {
            sendError(ctx, 400, name + " parameter is required");
            return null;
        }
        return value;
    }

    public static int intParam(RoutingContext ctx, String name, int defaultValue) throws ServerApiException {
        String value = ctx.request().getParam(name);
        if (value == null || value.isEmpty()) {
            return defaultValue;
        }
        try {
            return Integer.parseInt(value);
        } catch (NumberFormatException e) {
            throw new ServerApiException(400, name + " parameter must be an integer");
        }
    }

    public static JsonArray toJsonArray(List<String> items) {
        JsonArray array = new JsonArray();
        items.forEach(array::add);
        return array;
    }
}
