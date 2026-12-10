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
package nl.esi.comma.project.standard.test.util;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.zip.ZipInputStream;

import org.junit.jupiter.api.Test;

import com.google.inject.Injector;

import nl.asml.matala.server.api.GeneratorApi;
import nl.asml.matala.server.api.GeneratorApi.GenerationResult;
import nl.asml.matala.server.api.GeneratorApi.TestGenRequest;
import nl.esi.comma.project.standard.cli.StandardProjectCliSetup;

/**
 * Issues several {@code generateTests} requests concurrently and verifies that
 * every response only contains its own input, reports and output.
 */
class TestGenConcurrencyTest {
	private static final int REQUESTS = 4;

	@Test
	void concurrentRequestsAreIsolated() throws Exception {
		Injector injector = new StandardProjectCliSetup().createInjectorAndDoEMFRegistration();
		GeneratorApi api = injector.getInstance(GeneratorApi.class);
		Path workPath = Files.createTempDirectory("testgen-concurrency");

		var pool = Executors.newFixedThreadPool(REQUESTS);
		var startGate = new CountDownLatch(1);
		List<Future<GenerationResult>> futures = new ArrayList<>();
		List<String> names = new ArrayList<>();
		try {
			for (int i = 0; i < REQUESTS; i++) {
				// Different inputs: unique model name and unique (invalid) BPMN content per request.
				String name = "model_" + (char) ('a' + i) + "_" + (i * 7 + 3);
				names.add(name);
				byte[] bpmn = ("<unique-marker-" + name + "/>").getBytes(StandardCharsets.UTF_8);
				var request = new TestGenRequest(name, bpmn, null, 1 + i, 100 + i, 100 + i, null);
				futures.add(pool.submit(() -> {
					startGate.await();
					return api.generateTests(workPath, request);
				}));
			}
			startGate.countDown();

			for (int i = 0; i < REQUESTS; i++) {
				String own = names.get(i);
				GenerationResult result = futures.get(i).get(5, TimeUnit.MINUTES);
				assertNotNull(result);
				assertNotNull(result.cliArgs());
				assertEquals(own, result.cliArgs().get("bpmn-file"));

				// Output of one run must never contain another run's model name.
				for (String other : names) {
					if (!other.equals(own)) {
						assertFalse(String.valueOf(result.stdout()).contains(other), "stdout of " + own + " leaks " + other);
						assertFalse(String.valueOf(result.stderr()).contains(other), "stderr of " + own + " leaks " + other);
					}
				}

				if (!result.success()) {
					// No report could be produced; nothing more to check in a zip.
					continue;
				}
				Map<String, String> entries = unzip(Files.readAllBytes(result.zip()));
                            Files.deleteIfExists(result.zip());
				assertTrue(result.fileName().startsWith(own + "_"), "zip name " + result.fileName());
				assertTrue(entries.containsKey("report/StatusReport.json"), "missing StatusReport.json for " + own);
				assertEquals("<unique-marker-" + own + "/>", entries.get("bpmn/" + own + ".bpmn"));
				for (var entry : entries.entrySet()) {
					for (String other : names) {
						if (!other.equals(own)) {
							assertFalse(entry.getValue().contains(other),
									entry.getKey() + " of " + own + " leaks " + other);
						}
					}
				}
			}
		} finally {
			pool.shutdownNow();
		}
	}

	private static Map<String, String> unzip(byte[] zip) throws IOException {
		Map<String, String> entries = new HashMap<>();
		try (var zis = new ZipInputStream(new ByteArrayInputStream(zip))) {
			for (var e = zis.getNextEntry(); e != null; e = zis.getNextEntry()) {
				entries.put(e.getName(), new String(zis.readAllBytes(), StandardCharsets.UTF_8));
			}
		}
		return entries;
	}
}
