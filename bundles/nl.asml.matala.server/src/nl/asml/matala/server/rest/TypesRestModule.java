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

import java.nio.charset.StandardCharsets;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import io.vertx.ext.web.Router;
import io.vertx.ext.web.RoutingContext;
import io.vertx.ext.web.handler.BodyHandler;
import nl.asml.matala.server.api.TypesApi;

/** POST /types/outline - outline of a types definition. */
public class TypesRestModule implements RestModule {
    private static final Logger LOG = LoggerFactory.getLogger(TypesRestModule.class);
    private static final String ENDPOINT = "/types/outline";

    private final TypesApi typesApi;

    public TypesRestModule(TypesApi typesApi) {
        this.typesApi = typesApi;
    }

    @Override
    public void register(Router router) {
        router.post(ENDPOINT).handler(BodyHandler.create());
        router.post(ENDPOINT).handler(this::handlePost);
    }

    private void handlePost(RoutingContext ctx) {
        try {
            String typeName = ctx.request().getParam("typeName");
            var types = new String(ctx.body().buffer().getBytes(), StandardCharsets.UTF_8);
            sendJson(ctx, 200, typesApi.getOutline(types, typeName));
        } catch (Exception e) {
            sendFailure(ctx, LOG, "POST " + ENDPOINT, e);
        }
    }
}
