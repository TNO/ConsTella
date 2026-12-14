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
package nl.asml.matala.server.api;

import java.nio.file.Path;
import java.util.Map;

/**
 * Backend API for generating tests or simulation files from a BPMN model. The implementation is responsible
 * for project creation and running the generator. This interface is JSON-free; serialization is handled by
 * the REST layer.
 */
public interface GeneratorApi {

	/**
	 * @param modelName  name of the model (without extension), will be sanitized
	 * @param bpmn       content of the BPMN file
	 * @param webPath    path of the web directory containing {@code status_report.html}, may be {@code null}
	 * @param numTests   number of tests to generate
	 * @param depthLimit depth limit of the state space exploration
	 * @param stateLimit state limit of the state space exploration
	 * @param serverPath path of the CPN server directory (passed to the generator), may be {@code null}
	 */
	public static record TestGenRequest(String modelName, byte[] bpmn, Path webPath, int numTests, int depthLimit,
			int stateLimit, Path serverPath) {
	}

	/**
	 * @param modelName name of the model (without extension), will be sanitized
	 * @param bpmn      content of the BPMN file
	 * @param webPath   path of the web directory containing {@code status_report.html}, may be {@code null}
	 * @param baseName  name used (instead of {@code modelName}) for the file name of the result archive, may be
	 *                  {@code null}
	 */
	public static record SimulationGenRequest(String modelName, byte[] bpmn, Path webPath, String baseName) {
	}

	/**
	 * @param success    whether the generation succeeded
	 * @param returnCode return code of the generator (0 on success)
	 * @param stdout     standard output of the generator
	 * @param stderr     standard error of the generator
	 * @param cliArgs    arguments used for generation
	 * @param message    description of the result
	 * @param fileName   suggested file name of the archive, only available together with {@code zip}
	 * @param zip        the full result (including the report) as zip file, which is streamed to the client and
	 *                   deleted afterwards (so it can become large without being held in memory); {@code null}
	 *                   when no archive was produced
	 */
	public static record GenerationResult(boolean success, int returnCode, String stdout, String stderr,
			Map<String, Object> cliArgs, String message, String fileName, Path zip) {
	}

	/**
	 * Generates tests and returns them zipped.
	 *
	 * @param workPath directory in which temporary files can be created
	 */
	public GenerationResult generateTests(Path workPath, TestGenRequest request) throws ServerApiException;

	/**
	 * Generates the simulation files (CPN server module). On success the module is left in
	 * {@code workPath/src-gen/<task>/CPNServer/<modelName>}, so that the caller (e.g. the CPN server) can load
	 * it. When the generator reported an error, the full result is returned as zip archive, exactly like
	 * {@link #generateTests}.
	 *
	 * @param workPath directory in which the module is generated
	 */
	public GenerationResult generateSimulation(Path workPath, SimulationGenRequest request)
			throws ServerApiException;
}
