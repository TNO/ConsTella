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

import java.nio.file.Path;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import io.vertx.ext.web.Router;
import io.vertx.ext.web.RoutingContext;
import io.vertx.ext.web.handler.BodyHandler;
import nl.asml.matala.server.api.GeneratorApi;
import nl.asml.matala.server.api.GeneratorApi.SimulationGenRequest;
import nl.asml.matala.server.api.GeneratorApi.TestGenRequest;

/**
 * <ul>
 * <li>POST /tests/generate - generates tests for a BPMN model (request body).</li>
 * <li>POST /simulation/generate - generates the simulation files of a BPMN model (request body) into the temp
 * output path.</li>
 * </ul>
 * Both respond with a zip containing the full result when available, otherwise with JSON (200 on success, 400 on
 * failure).
 */
public class GeneratorRestModule implements RestModule {
    private static final Logger LOG = LoggerFactory.getLogger(GeneratorRestModule.class);
    private static final String TESTS_ENDPOINT = "/tests/generate";
    private static final String SIMULATION_ENDPOINT = "/simulation/generate";

    private final GeneratorApi api;
    private final Path tempPath;
    /** Fixed at startup; never taken from the client. May be {@code null}. */
    private final Path serverPath;
    /** Fixed at startup; never taken from the client. May be {@code null}. */
    private final Path webPath;

    public GeneratorRestModule(GeneratorApi api, Path tempPath, Path serverPath, Path webPath) {
        this.api = api;
        this.tempPath = tempPath;
        this.serverPath = serverPath;
        this.webPath = webPath;
    }

    @Override
    public void register(Router router) {
        router.post(TESTS_ENDPOINT).handler(BodyHandler.create());
        router.post(TESTS_ENDPOINT).handler(this::handleTests);
        router.post(SIMULATION_ENDPOINT).handler(BodyHandler.create());
        router.post(SIMULATION_ENDPOINT).handler(this::handleSimulation);
    }

    private void handleTests(RoutingContext ctx) {
        try {
            String name = requiredParam(ctx, "name");
            if (name == null) {
                return;
            }
            int numTests = intParam(ctx, "num-tests", 1);
            int depthLimit = intParam(ctx, "depth-limit", 1000);
            int stateLimit = intParam(ctx, "state-limit", 1000);
            var request = new TestGenRequest(name, ctx.body().buffer().getBytes(), webPath, numTests, depthLimit,
                    stateLimit, serverPath);
            executeBlocking(ctx, LOG, "POST " + TESTS_ENDPOINT, () -> api.generateTests(tempPath, request),
                    r -> sendGenerationResult(ctx, name, r));
        } catch (Exception e) {
            sendFailure(ctx, LOG, "POST " + TESTS_ENDPOINT, e);
        }
    }

    private void handleSimulation(RoutingContext ctx) {
        try {
            String name = requiredParam(ctx, "name");
            if (name == null) {
                return;
            }
            var request = new SimulationGenRequest(name, ctx.body().buffer().getBytes(), webPath,
                    ctx.request().getParam("base-name"));
            executeBlocking(ctx, LOG, "POST " + SIMULATION_ENDPOINT, () -> api.generateSimulation(tempPath, request),
                    r -> sendGenerationResult(ctx, name, r));
        } catch (Exception e) {
            sendFailure(ctx, LOG, "POST " + SIMULATION_ENDPOINT, e);
        }
    }
}
