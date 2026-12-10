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

import io.vertx.ext.web.Router;

/**
 * A self-contained group of REST endpoints. {@link RestServer} only manages the
 * server lifecycle; every endpoint group registers its own routes (including
 * any body handlers it needs) on the shared {@link Router}.
 */
public interface RestModule {

    /** Registers the routes of this module on the given router. */
    void register(Router router);
}
