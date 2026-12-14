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

import static nl.asml.matala.server.rest.RestResponses.*;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import com.google.gson.JsonObject;

import io.vertx.core.buffer.Buffer;
import io.vertx.ext.web.Router;
import io.vertx.ext.web.RoutingContext;
import io.vertx.ext.web.handler.BodyHandler;
import nl.asml.matala.server.api.FileContent;
import nl.asml.matala.server.api.FileServerApi;
import nl.asml.matala.server.api.FileServerApi.DirectoryListing;
import nl.asml.matala.server.api.FileServerApi.FileResult;

/**
 * <ul>
 * <li>GET /files - list directory or read file</li>
 * <li>POST /files - create/overwrite file</li>
 * <li>PUT /files - update existing file</li>
 * </ul>
 */
public class FilesRestModule implements RestModule {
    private static final Logger LOG = LoggerFactory.getLogger(FilesRestModule.class);
    private static final String ENDPOINT = "/files";

    private final FileServerApi fileServerApi;

    public FilesRestModule(FileServerApi fileServerApi) {
        this.fileServerApi = fileServerApi;
    }

    @Override
    public void register(Router router) {
        router.post(ENDPOINT).handler(BodyHandler.create());
        router.put(ENDPOINT).handler(BodyHandler.create());
        router.get(ENDPOINT).handler(this::handleGet);
        router.post(ENDPOINT).handler(this::handlePost);
        router.put(ENDPOINT).handler(this::handlePut);
    }

    private void handleGet(RoutingContext ctx) {
        try {
            String path = ctx.request().getParam("path");
            String extension = ctx.request().getParam("extension");
            if (path == null || path.isEmpty()) {
                path = ".";
            }

            FileResult result = fileServerApi.listOrReadFiles(path, extension);
            switch (result) {
                case DirectoryListing listing -> {
                    var json = new JsonObject();
                    json.addProperty("path", listing.path());
                    json.add("folders", toJsonArray(listing.folders()));
                    json.add("files", toJsonArray(listing.files()));
                    sendJson(ctx, 200, json.toString());
                }
                case FileContent file -> ctx.response()
                        .putHeader("Content-Type", file.mimeType())
                        .end(Buffer.buffer(file.content()));
            }
        } catch (Exception e) {
            sendFailure(ctx, LOG, "GET " + ENDPOINT, e);
        }
    }

    private void handlePost(RoutingContext ctx) {
        try {
            String path = requiredParam(ctx, "path");
            if (path == null) {
                return;
            }
            var result = fileServerApi.createFile(path, ctx.body().buffer().getBytes());
            sendWriteResult(ctx, 201, result);
        } catch (Exception e) {
            sendFailure(ctx, LOG, "POST " + ENDPOINT, e);
        }
    }

    private void handlePut(RoutingContext ctx) {
        try {
            String path = requiredParam(ctx, "path");
            if (path == null) {
                return;
            }
            var result = fileServerApi.updateFile(path, ctx.body().buffer().getBytes());
            sendWriteResult(ctx, 200, result);
        } catch (Exception e) {
            sendFailure(ctx, LOG, "PUT " + ENDPOINT, e);
        }
    }
}
