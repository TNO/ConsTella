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
package nl.esi.comma.project.standard.cli.server;

import static nl.esi.comma.project.standard.cli.server.GenerationSupport.deleteRecursively;
import static nl.esi.comma.project.standard.cli.server.GenerationSupport.sanitizeVariableName;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.LocalDateTime;
import java.time.format.DateTimeFormatter;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.concurrent.ThreadLocalRandom;

import com.google.inject.Inject;
import com.google.inject.Provider;

import nl.asml.matala.server.api.GeneratorApi;
import nl.asml.matala.server.api.ServerApiException;
import nl.esi.xtext.types.generator.XPlusMain;

/**
 * Generates tests or simulation files for a BPMN model: creates the project and runs the generator in the
 * current process. Both share {@link #generate(Job)}; they only differ in the project file, the directory layout
 * and what happens on success.
 * <ul>
 * <li>Tests: the result is always returned as zip archive.</li>
 * <li>Simulation: on success the module is left in the work directory under
 * {@code src-gen/<task>/CPNServer/<modelName>}, so that it can be loaded by the CPN server. When the generator
 * reports an error, the full result (including the status report) is returned as zip archive, exactly like
 * test generation.</li>
 * </ul>
 */
public class GeneratorApiImpl implements GeneratorApi {
	private static final String TESTS_TASK_NAME = "testgen";
	private static final String SIMULATION_TASK_NAME = "server";

	@Inject
	private Provider<XPlusMain> mainProvider;

	/**
	 * Describes one generation.
	 *
	 * @param what        what is generated, for messages
	 * @param modelName   sanitized model name
	 * @param bpmn        content of the BPMN file
	 * @param project     content of the project file
	 * @param cliArgs     arguments used for generation
	 * @param webPath     web directory containing {@code status_report.html}, may be {@code null}
	 * @param inputDir    directory to write the BPMN and project file to
	 * @param genDir      output directory of the generator (receives the {@code report} folder)
	 * @param resultDir   directory in which the zip contents are assembled
	 * @param zipFile     the zip file to create (outside of {@code resultDir})
	 * @param zipName     suggested file name of the zip
	 * @param projectName name of the Eclipse project in the zip
	 * @param cleanupDir  directory to delete afterwards
	 * @param keepOnSuccess when {@code true}: the {@code cleanupDir} is kept and no zip is created when the
	 *                    generator did not report an error (the result is then a success without zip); when
	 *                    {@code false} the zip is always created and the result is a success
	 * @param failure     message for a failed generation that produced a zip
	 * @param displayName name of the BPMN and project file inside the zip
	 * @param zipProject  content of the project file inside the zip
	 */
	private record Job(String what, String modelName, byte[] bpmn, String project, Map<String, Object> cliArgs,
			Path webPath, Path inputDir, Path genDir, Path resultDir, Path zipFile, String zipName,
			String projectName, Path cleanupDir, boolean keepOnSuccess, String failure, String displayName,
			String zipProject) {
	}

	@Override
	public GenerationResult generateTests(Path workPath, TestGenRequest request) throws ServerApiException {
		var modelName = modelName(request.modelName());
		var uid = newUid();

		Map<String, Object> cliArgs = new LinkedHashMap<>();
		cliArgs.put("bpmn-file", modelName);
		cliArgs.put("num-tests", request.numTests());
		cliArgs.put("depth-limit", request.depthLimit());
		cliArgs.put("state-limit", request.stateLimit());

		var work = workPath.toAbsolutePath().normalize();
		var modelDir = work.resolve(uid);
		var rootDir = modelDir.resolve("src-gen");
		return generate(new Job("test cases", modelName, request.bpmn(), testsProject(modelName, request), cliArgs,
				request.webPath(), modelDir, rootDir, rootDir.resolve(TESTS_TASK_NAME), work.resolve(uid + ".zip"),
				modelName + "_" + uid + ".zip", modelName + "_" + uid, modelDir, false, "Tests generated", modelName,
				testsProject(modelName, request)));
	}

	@Override
	public GenerationResult generateSimulation(Path workPath, SimulationGenRequest request)
			throws ServerApiException {
		// The request model name is unique (it is used as module name by the CPN server). The files are generated
		// with the plain base name in a request-local directory, exactly like test generation.
		var moduleName = modelName(request.modelName());
		var modelName = request.baseName() == null || request.baseName().isBlank() ? moduleName
				: modelName(request.baseName());
		Map<String, Object> cliArgs = new LinkedHashMap<>();
		cliArgs.put("bpmn-file", modelName);

		var work = workPath.toAbsolutePath().normalize();
		var uid = newUid();
		// The request directory is named after the unique module name; on success it is kept and used as is by
		// the CPN server: <work>/<moduleName>/src-gen/server/CPNServer/<modelName>
		var modelDir = work.resolve(moduleName);
		var rootDir = modelDir.resolve("src-gen");
		var project = simulationProject(modelName);
		return generate(new Job("simulation", modelName, request.bpmn(), project, cliArgs, request.webPath(),
				modelDir, rootDir, modelDir.resolve("result"), work.resolve(uid + ".zip"),
				modelName + "_" + uid + ".zip", modelName, modelDir, true, "Package generation failed", modelName,
				project));
	}

	private GenerationResult generate(Job job) throws ServerApiException {
		var modelName = job.modelName();
		var keep = false;
		try {
			Files.createDirectories(job.inputDir());
			Files.write(job.inputDir().resolve(modelName + ".bpmn"), job.bpmn());
			var prjFile = job.inputDir().resolve(modelName + ".prj");
			Files.writeString(prjFile, job.project(), StandardCharsets.UTF_8);

			var outcome = GenerationSupport.run(mainProvider.get(), prjFile, job.genDir());

			if (job.keepOnSuccess() && outcome.returnCode() == 0) {
				keep = true;
				return new GenerationResult(true, outcome.returnCode(), outcome.stdout(), outcome.stderr(),
						job.cliArgs(), "Package generated successfully", null, null);
			}

			var generatedReport = job.genDir().resolve("report");
			if (!Files.isDirectory(generatedReport)) {
				return new GenerationResult(false, outcome.returnCode(), outcome.stdout(), outcome.stderr(),
						job.cliArgs(), "Error generating " + job.what() + " from file " + modelName
								+ ": no report was generated",
						null, null);
			}
			var zip = GenerationSupport.packageResult(job.resultDir(), generatedReport, job.projectName(), outcome,
					job.cliArgs(), job.webPath(), job.zipFile(),
					Map.of(job.displayName() + ".bpmn", job.bpmn(), job.displayName() + ".prj",
							job.zipProject().getBytes(StandardCharsets.UTF_8)));
			return new GenerationResult(!job.keepOnSuccess(), outcome.returnCode(), outcome.stdout(),
					outcome.stderr(), job.cliArgs(), job.failure(), job.zipName(), zip);
		} catch (IOException e) {
			throw new ServerApiException(500, "Error generating " + job.what() + ": " + e.getMessage(), e);
		} finally {
			if (!keep) {
				deleteRecursively(job.cleanupDir());
			}
		}
	}

	private static String newUid() {
		return LocalDateTime.now().format(DateTimeFormatter.ofPattern("yyyyMMddHHmmssSSS")) + "_"
				+ ThreadLocalRandom.current().nextInt(1000, 10000);
	}

	private static String modelName(String requested) {
		var modelName = sanitizeVariableName(requested);
		return modelName.isEmpty() ? "model" : modelName;
	}

	private static String testsProject(String modelName, TestGenRequest request) {
		var serverPath = request.serverPath() == null ? ""
				: request.serverPath().toAbsolutePath().normalize().toString().replace('\\', '/');
		return String.format("""
				Project project {
				  Generate Tests {
				    %s {
				      bpmn-file "%s.bpmn"
				      num-tests %d
				      depth-limit %d
				      state-limit %d
				      cpnserver-path "%s"
				    }
				  }
				}
				""", TESTS_TASK_NAME, modelName, request.numTests(), request.depthLimit(), request.stateLimit(),
				serverPath);
	}

	private static String simulationProject(String modelName) {
		return String.format("""
				Project project {
				    Generate Simulator {
				        %s {
				          bpmn-file "%s.bpmn"
				        }
				    }
				}
				""", SIMULATION_TASK_NAME, modelName);
	}
}
