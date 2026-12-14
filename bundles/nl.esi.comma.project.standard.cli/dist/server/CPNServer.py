#!/usr/bin/env python3
#
# Copyright (c) 2024, 2025 TNO-ESI
#
# See the NOTICE file(s) distributed with this work for additional
# information regarding copyright ownership.
#
# This program and the accompanying materials are made available
# under the terms of the MIT License which is available at
# https://opensource.org/licenses/MIT
#
# SPDX-License-Identifier: MIT
#

"""CPN Server - LSP-based BPMN Model Simulator

FastAPI web server providing REST API endpoints for BPMN model simulation and
test generation. Manages LSP subprocess on a dynamically allocated WebSocket
port, forwarding WebSocket messages between clients and the Language Server
Protocol backend. Supports scenario loading, state management, and transition
firing.
"""

import os
import sys
import json
import tempfile
import subprocess
import threading
import asyncio
import socket
import logging
import time
import webbrowser
import argparse
from typing import Optional
from contextlib import asynccontextmanager

try:
    from . import CPNUtils as utils   # when run as package (-m server.CPNServer)
except ImportError:
    import CPNUtils as utils          # when run directly (python server/CPNServer.py)

from fastapi import FastAPI, UploadFile, File, Form, WebSocket, WebSocketDisconnect, Body, Request
from fastapi.responses import JSONResponse, FileResponse, Response, StreamingResponse
from starlette.background import BackgroundTask
from fastapi.middleware.cors import CORSMiddleware

import websockets
import httpx

# Configure logging with colored errors and warnings
class PrefixedFormatter(logging.Formatter):
    """Custom formatter that adds colors for errors and warnings"""
    
    # ANSI color codes
    RED = '\033[31m'      # Red for errors
    YELLOW = '\033[33m'   # Yellow for warnings
    RESET = '\033[0m'     # Reset to default
    
    def format(self, record):
        if record.levelno == logging.ERROR:
            record.msg = f"{self.RED}{record.msg}{self.RESET}"
        elif record.levelno == logging.WARNING:
            record.msg = f"{self.YELLOW}{record.msg}{self.RESET}"
        return super().format(record)

handler = logging.StreamHandler()
handler.setFormatter(PrefixedFormatter("%(asctime)s - %(message)s"))
logging.basicConfig(level=logging.INFO, handlers=[handler])
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)  # Default to INFO, can be set to DEBUG with command-line flag

SERVER_PATH = os.path.dirname(os.path.abspath(__file__))
                           
BPMN4S_JAR_NAME = "bpmn4s-toolchain.jar"
BPMN4S_GEN = os.path.join(SERVER_PATH, BPMN4S_JAR_NAME)
JAVA_REL_PATH = ("jre", "bin", "java.exe")
JAVA_PATH = os.path.join(SERVER_PATH, *JAVA_REL_PATH)
JAVA_DEBUG_PORT_LSP = 4000

SYS_TEMP = tempfile.gettempdir()
BPMN4S_TEMP = os.path.join(SYS_TEMP,'bpmn4s')

if not os.path.exists(BPMN4S_TEMP):
    os.makedirs(BPMN4S_TEMP)

# Development mode (--dev): the Java server is already running (e.g. started from Eclipse) on fixed ports and
# with a fixed output path, instead of being started (with free ports and a private temp directory) by this server.
# Both servers must be started with the same --output-path, --web-path, --server-path and --repository-path.
DEV_MODE = '--dev' in sys.argv
DEV_REST_PORT = 9091   # default of the Java ServerLauncher (--rest-port)
DEV_LSP_PORT = 9092    # default of the Java ServerLauncher (--lsp-port)
DEV_OUTPUT_PATH = os.path.join(BPMN4S_TEMP, 'dev')

TEMP_FILE: Optional[tempfile.TemporaryDirectory] = None
if DEV_MODE:
    # Fixed output path, shared with the (manually started) Java server: pass the same path as --output-path
    TEMP_PATH = DEV_OUTPUT_PATH
    os.makedirs(TEMP_PATH, exist_ok=True)
else:
    TEMP_FILE = tempfile.TemporaryDirectory(prefix=f'{utils.gensym(prefix="cpnserver_",timestamp=True)}_', dir = BPMN4S_TEMP, ignore_cleanup_errors=True)
    TEMP_PATH = os.path.abspath(TEMP_FILE.name)
sys.path.append(TEMP_PATH)

# LSP subprocess port - will be set at runtime
LSP_PORT: Optional[int] = None

# REST file server port - will be set at runtime
REST_PORT: Optional[int] = None

# Static files path - will be set from command-line arguments
WEB_PATH = os.path.join(os.path.dirname(__file__), '..', 'web')

# Static files path - will be set from command-line arguments
MODELS_PATH = os.path.join(os.path.dirname(__file__), '..', 'models')

# LSP subprocess handle - set in __main__, used by lifespan for cleanup
lsp_proc: Optional[subprocess.Popen] = None

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup / shutdown hooks replacing Flask's try/finally pattern."""
    yield
    # Shutdown
    logger.info("Shutting down server...")
    if lsp_proc is not None and lsp_proc.poll() is None:
        logger.debug("Terminating LSP subprocess...")
        lsp_proc.terminate()
        try:
            lsp_proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            logger.debug("LSP subprocess did not respond, force terminating...")
            lsp_proc.kill()
            lsp_proc.wait()
    if TEMP_FILE is not None:
        TEMP_FILE.cleanup()
    logger.info("Server shutdown complete")

# Initiating a FastAPI application
app = FastAPI(lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)

class GenerationReportZip(Exception):
    """Generation reported an error; carries the full result (zip) as returned by the Java REST server,
    which is handled by the frontend exactly like the result of test generation."""
    def __init__(self, response: StreamingResponse):
        super().__init__("Generation failed, result available as zip")
        self.response = response

async def _post_streaming(fragment: str, params: dict, content: bytes):
    """POST to the Java REST server without buffering zip responses.

    A zip response is streamed through to the client (returned as StreamingResponse, the connection is closed
    when the stream ends). Any other response is read completely and returned as httpx.Response.
    """
    client = httpx.AsyncClient(timeout=None)
    try:
        request = client.build_request("POST", f"{_rest_url()}/{fragment}", params=params, content=content)
        resp = await client.send(request, stream=True)
    except BaseException:
        await client.aclose()
        raise

    async def close():
        await resp.aclose()
        await client.aclose()

    if resp.headers.get("content-type", "").startswith("application/zip"):
        headers = {name: resp.headers[name] for name in ("content-disposition", "content-length") if name in resp.headers}
        return StreamingResponse(resp.aiter_raw(), status_code=resp.status_code, headers=headers,
                                 media_type="application/zip", background=BackgroundTask(close))
    try:
        await resp.aread()
    finally:
        await close()
    return resp

async def generate_model_files(model_name: str, contents: bytes, base_name: Optional[str] = None) -> subprocess.CompletedProcess:
    """Let the Java REST server generate the simulation files of a BPMN model.

    The Java server writes the bpmn/prj files and the generated module into TEMP_PATH
    (its --output-path). Raises GenerationReportZip when the generator reported an error and
    BPMN4SException when no report is available.
    """
    try:
        params = {"name": model_name}
        if base_name:
            params["base-name"] = base_name
        resp = await _post_streaming("simulation/generate", params, contents)
    except httpx.RequestError as e:
        raise Exception(f"Connection failed to REST server: {e}")
    if isinstance(resp, StreamingResponse):
        raise GenerationReportZip(resp)
    try:
        info = resp.json()["response"]
    except Exception:
        raise Exception(f"Unexpected response from REST server ({resp.status_code}): {resp.text}")
    result = subprocess.CompletedProcess(
        args=["simulation/generate", model_name],
        returncode=info.get("returncode", 1),
        stdout=(info.get("stdout") or "").encode("utf-8"),
        stderr=(info.get("stderr") or "").encode("utf-8"),
    )
    if resp.status_code != 200 or result.returncode != 0:
        raise utils.BPMN4SException(cliargs=info.get("cliargs", {'bpmn-file': model_name}), result=result)
    return result

async def build_and_load_model(model_name: str, contents: bytes, base_name: Optional[str] = None):
    model_name = utils.sanitize_variable_name(model_name)
    taskname:str = "server"
    # Generate the module (in the Java REST server)
    result = await generate_model_files(model_name, contents, base_name)
    if result.stdout:
        logger.debug("build_and_load_model stdout: %s", result.stdout.decode('utf-8', errors='replace').rstrip())
    if result.stderr:
        logger.debug("build_and_load_model stderr: %s", result.stderr.decode('utf-8', errors='replace').rstrip())

    # The Java server generated everything in <TEMP_PATH>/<model_name>/src-gen/<task>/CPNServer/<base name>;
    # use that module as is, only the bpmn/prj input files are moved into its bpmn folder.
    file_name = utils.sanitize_variable_name(base_name) if base_name else model_name
    request_dir = os.path.join(TEMP_PATH, model_name)
    module_dir = os.path.join(request_dir, 'src-gen', taskname, 'CPNServer', file_name)
    bpmn_dir = os.path.join(module_dir, 'bpmn')
    os.makedirs(bpmn_dir, exist_ok=True)
    utils.move(os.path.join(request_dir, f"{file_name}.*"), bpmn_dir)
    # Now load the module
    module = utils.load_module(source=model_name, location=module_dir)
    return module, result

def _normalized_upload_basename(upload_filename: str) -> str:
    """Normalize uploaded names so generated PRJ references match saved BPMN files."""
    base_name, _ = os.path.splitext(upload_filename)
    normalized = utils.sanitize_variable_name(base_name)
    return normalized if normalized else "model"

# The endpoint of our FastAPI app
@app.post("/BPMNParser")
async def handle_bpmn(bpmn_file: UploadFile = File(alias="bpmn-file")):
    fname = bpmn_file.filename
    filename = _normalized_upload_basename(fname) + utils.gensym(prefix="_",timestamp=True)
    contents = await bpmn_file.read()

    status_code = 200
    response = {'response': {'uuid': filename}}
    try:
        if utils.is_loaded_module(filename): 
            raise Exception(F"BPMN model '{filename}' is already loaded!")
        module, result = await build_and_load_model(filename, contents, _normalized_upload_basename(fname))
        loaded = response['response']
        loaded['message'] = 'Package loaded successfully'
        loaded['returncode'] = result.returncode
        loaded['stdout'] = result.stdout.decode('utf-8').replace('\r\n','\n')
        loaded['stderr'] = result.stderr.decode('utf-8').replace('\r\n','\n')
    except GenerationReportZip as e:
        return e.response
    except utils.BPMN4SException as e:
        status_code = 400
        failed = response['response']
        failed['message'] = 'Package loading failed'
        failed['returncode'] = e.returncode
        failed['stdout'] = e.stdout
        failed['stderr'] = e.stderr
        failed['cliargs'] = e.cliargs
    except Exception as e:
        status_code = 400
        failed = response['response']
        failed['exception'] = format_error(e)

    # return the response as JSON
    return JSONResponse(response, status_code=status_code)


@app.post("/TestGenerator")
async def test_generator(
    bpmn_file: UploadFile = File(alias="bpmn-file"),
    prj_params: Optional[str] = Form(None, alias="prj-params"),
):
    """Proxy test generation to the Java REST server, which creates the project,
    runs the generator and returns the zipped result."""
    _args = json.loads(prj_params) if prj_params else {}

    params = {
        "name": _normalized_upload_basename(bpmn_file.filename),
        "num-tests": _args.get('num-tests', 1),
        "depth-limit": _args.get('depth-limit', 1000),
        "state-limit": _args.get('state-limit', 1000),
    }
    contents = await bpmn_file.read()
    # Test generation can take long, so no timeout
    return await _proxy_to_rest("POST", "tests/generate", params=params, body=contents, timeout=None)

# The endpoint of our FastAPI app
@app.delete("/BPMNParser/{uuid}")
async def handle_delete_bpmn(uuid: str):
    response = {'response': f'Error (un)loading Package {uuid}'}
    with utils.lock_handle_bpmn(): 
        if utils.get_cpn(uuid) is not None:
            utils.unload_module(uuid)
            response['response'] = f'Package {uuid} has been unloaded'
        else:
            response['response'] = f'Package {uuid} does not exist'
    # return the response as JSON
    return JSONResponse(response)


# The endpoints of our FastAPI app
@app.get("/CPNServer/{uuid}")
async def handle_request(uuid: str):
    logger.debug(f'Received Request [{uuid}]: request_cpn')

    response = {}
    pn = utils.get_cpn(uuid)
    if not pn is None:
        response['response'] = f'CPN "{uuid}" preloaded'
    else:
        response['error'] = f'CPN "{uuid}" not loaded.'

    return JSONResponse(response)


@app.post("/CPNServer/{uuid}/scenario/load")
async def handle_scenario_load(uuid: str, scenario_file: UploadFile = File(alias="scenario-file")):
    logger.debug(f'Received Request [{uuid}]: load_scenario')
    pn = utils.get_cpn(uuid)

    status_code = 200
    response = {}
    try:
        contents = await scenario_file.read()
        scenarioJson = json.loads(contents)
        pn.loadScenario(scenarioJson)
        response['message'] = 'The scenario has been loaded'
        response['steps'] = len(scenarioJson)

    except Exception as e:
        status_code = 400
        response['exception'] = format_error(e)

    return JSONResponse(response, status_code=status_code)


@app.get("/CPNServer/{uuid}/markings")
async def handle_markings(uuid: str):
    logger.debug(f'Received Request [{uuid}]: get_marking')
    pn = utils.get_cpn(uuid)
    json_data = {}
    current_marking = pn.getCurrentMarking()
    for k in current_marking:
        json_data[k] = current_marking[k].items()  # convert multi-set to list with items()
    response = {'response': json_data}
    return JSONResponse(response)


@app.get("/CPNServer/{uuid}/transitions/enabled")
async def handle_transitions_enabled(uuid: str):
    logger.debug(f'Received Request [{uuid}]: get_enabled_transitions')
    pn = utils.get_cpn(uuid)
    status_code = 200
    response = {'id_mode_dict': {},
                'id_transition_dict': {}}
    try:
        enabled_transitions = pn.getEnabledTransitions()
        for _k, _v in enabled_transitions.items():
            # print(_k)  # choice ids
            # print(_v[0].name)  # transition object
            # print(_v[1].dict())  # substitution object
            response['id_mode_dict'][_k] = _v[1].dict()
            response['id_transition_dict'][_k] = _v[0].name
    except Exception as e:
        status_code = 400
        response['exception'] = format_error(e)

    return JSONResponse(response, status_code=status_code)


@app.post("/CPNServer/{uuid}/transition/fire")
async def handle_transition_fire(uuid: str, payload: dict):
    logger.debug(f'Received Request [{uuid}]: fire_transition')
    pn = utils.get_cpn(uuid)
    choice = payload['choice']
    enabled_t = pn.getEnabledTransitions()
    _r = pn.fireEnabledTransition(enabled_t, choice)

    marks_data = {}
    for idx, item in enumerate(_r):
        marks_data[idx] = {}
        for k in item:
            marks_data[idx][k] = item[k].items()  # convert multi-set to list with items()
    response = {'response': {'executed_transition_idx': choice, 'markings_consumed': marks_data[0],'markings_produced': marks_data[1]}}
    return JSONResponse(response)


@app.post("/CPNServer/{uuid}/markings/save")
async def handle_markings_save(uuid: str):
    logger.debug(f'Received Request [{uuid}]: save_marking')
    pn = utils.get_cpn(uuid)
    pn.saveMarking()
    response = {'response': 'The marking has been saved'}
    return JSONResponse(response)


@app.post("/CPNServer/{uuid}/markings/restore")
async def handle_markings_reload(uuid: str):
    logger.debug(f'Received Request [{uuid}]: set_marking')
    pn = utils.get_cpn(uuid)
    pn.gotoSavedMarking()
    response = {'response': 'The net has been restored to saved state'}
    return JSONResponse(response)

@app.post("/CPNServer/{uuid}/markings/goto")
async def handle_markings_goto(uuid: str, payload: dict):
    logger.debug(f'Received Request [{uuid}]: goto_marking')
    pn = utils.get_cpn(uuid)
    index = payload['index']
    pn.gotoMarking(index)
    response = {'response': 'The net has been restored to the marking'}
    return JSONResponse(response)

# The root will serve index.html from ../web
@app.get("/")
async def index():
    response = FileResponse(os.path.join(WEB_PATH, "index.html"))
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    return response

# ---- File server proxy (forwards to Java REST server) ----

def _rest_url() -> str:
    """Base URL of the Java REST file server."""
    return f"http://127.0.0.1:{REST_PORT}"

async def _proxy_to_rest(
    method: str,
    fragment: str,
    path: Optional[str] = None,
    body: bytes = None,
    params: dict = None,
    require_path: bool = False,
    timeout: Optional[float] = None,  # None = no timeout; some operations take more than 10 minutes
) -> Response:
    """
    Generic proxy handler for forwarding requests to Java REST server.

    @param method: HTTP method ("GET", "POST", "PUT")
    @param path: File path for POST/PUT operations
    @param body: Request body for POST/PUT operations
    @param params: Query parameters for GET operations
    @return: Response from REST server (raw bytes with original Content-Type) or error response
    """
    if REST_PORT is None:
        return JSONResponse({"error": "REST file server not available"}, status_code=503)
    
    request_params = dict(params or {})
    if path is not None and "path" not in request_params:
        request_params["path"] = path

    if require_path and method in {"POST", "PUT"} and ("path" not in request_params or request_params["path"] == ""):
            return JSONResponse({"error": "path parameter is required"}, status_code=400)
    
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            if method == "GET":
                resp = await client.get(f"{_rest_url()}/{fragment}", params=request_params)
            elif method == "POST":
                resp = await client.post(f"{_rest_url()}/{fragment}", params=request_params, content=body)
            elif method == "PUT":
                resp = await client.put(f"{_rest_url()}/{fragment}", params=request_params, content=body)
            elif method == "DELETE":
                resp = await client.delete(f"{_rest_url()}/{fragment}", params=request_params, content=body)
            elif method == "PATCH":
                resp = await client.patch(f"{_rest_url()}/{fragment}", params=request_params, content=body)
            else:
                return JSONResponse({"error": "Unsupported HTTP method"}, status_code=405)

        media_type = resp.headers.get("content-type", "application/octet-stream")
        response_headers = {}
        if "content-disposition" in resp.headers:
            response_headers["Content-Disposition"] = resp.headers["content-disposition"]
        return Response(content=resp.content, status_code=resp.status_code, media_type=media_type, headers=response_headers)

    except httpx.TimeoutException:
        logger.error(f"REST server request timeout ({method})")
        return JSONResponse({"error": "REST server timeout"}, status_code=504)
    except httpx.RequestError as e:
        logger.error(f"REST server connection error ({method}): {e}")
        return JSONResponse({"error": "Connection failed to REST server"}, status_code=502)
    except Exception as e:
        logger.error(f"Unexpected error in {method} /{fragment}: {e}")
        return JSONResponse({"error": "Internal server error"}, status_code=500)

@app.api_route("/files", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
@app.api_route("/files/{subpath:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
@app.api_route("/types", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
@app.api_route("/types/{subpath:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
async def proxy_rest_any(subpath: str = "", request: Request = None):
    """Proxy any /files* and /types/* request to Java REST server."""
    method = request.method.upper()
    params = dict(request.query_params)
    body = await request.body() if method in {"POST", "PUT", "PATCH", "DELETE"} else None
    group = "types" if request.url.path.startswith("/types") else "files"
    fragment = group if subpath == "" else f"{group}/{subpath}"
    return await _proxy_to_rest(
        method,
        fragment=fragment,
        params=params,
        body=body,
        require_path=(subpath == ""),
    )

# This route handles any web files in the root directory
@app.get("/{path:path}")
async def get(path: str):
    return serve_web(path)

def serve_web(path: str):
    web_file = os.path.join(WEB_PATH, path)
    if os.path.exists(web_file):
        return FileResponse(web_file)
    else:
        return JSONResponse({"error": f"File not found {path}"}, status_code=404)

# A Proxy to the java lsp server via WebSocket
@app.websocket("/lsp")
async def lsp_endpoint(ws: WebSocket):
    """WebSocket endpoint that proxies messages to LSP subprocess."""
    await ws.accept()
    logger.info("Client connected to LSP endpoint...")

    if LSP_PORT is None:
        logger.error("Error: LSP subprocess port not set")
        try:
            error_msg = {
                "jsonrpc": "2.0",
                "error": {"code": -32603, "message": "LSP server not available"},
            }
            await ws.send_text(json.dumps(error_msg))
        except Exception:
            pass
        await ws.close()
        return

    backend_url = f"ws://127.0.0.1:{LSP_PORT}"
    try:
        async with websockets.connect(backend_url) as lsp_ws:
            logger.info(f"Connected to LSP subprocess on port {LSP_PORT}")

            async def client_to_backend():
                """Forward messages from browser client -> LSP backend."""
                try:
                    while True:
                        data = await ws.receive_text()
                        await lsp_ws.send(data)
                except WebSocketDisconnect:
                    logger.info("LSP client disconnected")
                except Exception as e:
                    logger.debug(f"client_to_backend ended: {e}")

            async def backend_to_client():
                """Forward messages from LSP backend -> browser client."""
                try:
                    async for message in lsp_ws:
                        if isinstance(message, str):
                            await ws.send_text(message)
                        elif isinstance(message, bytes):
                            await ws.send_bytes(message)
                except websockets.exceptions.ConnectionClosed:
                    logger.info("LSP backend connection closed")
                except Exception as e:
                    logger.debug(f"backend_to_client ended: {e}")

            # Run both directions concurrently; first to finish cancels the other
            done, pending = await asyncio.wait(
                [
                    asyncio.create_task(client_to_backend()),
                    asyncio.create_task(backend_to_client()),
                ],
                return_when=asyncio.FIRST_COMPLETED,
            )
            for task in pending:
                task.cancel()

    except Exception as e:
        logger.error(f"LSP proxy error: {e}")
    finally:
        try:
            await ws.close()
        except Exception:
            pass
        logger.info("LSP endpoint cleanup complete")

def format_error(e: Exception) -> str:
    return f"{type(e).__name__}: {str(e)}"

# Running the API
if __name__ == "__main__":
    import uvicorn

    logger.info(f'# Using temporary directory:  "{TEMP_PATH}"')

    # Parse command-line arguments
    parser = argparse.ArgumentParser(description='BPMN4S CPN Server')
    parser.add_argument('--web-path', type=str, default=WEB_PATH, help='Path to static files directory')
    parser.add_argument('--server-path', type=str, default=SERVER_PATH, help='Path to static server directory')
    parser.add_argument('--repository-path', type=str, default=MODELS_PATH, help='Path to model repository (passed to Java REST server)')
    parser.add_argument('--debug', action='store_true', help='Enable debug logging')
    parser.add_argument('--dev', action='store_true',
                        help=f'Development mode: do not start the Java server, assume it is already running on '
                             f'--rest-port/--lsp-port and uses output path "{DEV_OUTPUT_PATH}"')
    parser.add_argument('--rest-port', type=int, default=DEV_REST_PORT, help='REST port of the running Java server (only with --dev)')
    parser.add_argument('--lsp-port', type=int, default=DEV_LSP_PORT, help='LSP port of the running Java server (only with --dev)')
    args = parser.parse_args()
    WEB_PATH = args.web_path
    SERVER_PATH = args.server_path
    REPOSITORY_PATH_ARG = os.path.normpath(os.path.abspath(args.repository_path))
    BPMN4S_GEN = os.path.join(SERVER_PATH, BPMN4S_JAR_NAME)
    JAVA_PATH = os.path.join(SERVER_PATH, *JAVA_REL_PATH)

    # Set logging level based on debug flag
    if args.debug:
        logger.setLevel(logging.DEBUG)


    # Find a free port for LSP subprocess
    def find_free_port() -> Optional[int]:
        """Find a free port by letting the OS assign one, then return it."""
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.bind(("127.0.0.1", 0))  # 0 = let OS choose a free port
            port = s.getsockname()[1]
            s.close()
            return port
        except OSError as e:
            logger.error(f"Failed to find free port: {e}")
            return None

    def ensure_port_available(port: int, purpose: str) -> bool:
        """Return whether a fixed port needed for debugging is available."""
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.bind(("127.0.0.1", port))
            s.close()
            return True
        except OSError:
            logger.warning(f"Port {port} is not available for {purpose}; continuing without Java debugging.")
            return False

    if args.dev:
        lsp_port = args.lsp_port
        rest_port = args.rest_port
    else:
        lsp_port = find_free_port()
        if lsp_port is None:
            logger.error("Failed to find an available port for LSP subprocess. Please check your system resources.")
            sys.exit(1)

        rest_port = find_free_port()
        if rest_port is None:
            logger.error("Failed to find an available port for REST file server. Please check your system resources.")
            sys.exit(1)

    # Set global ports for proxy endpoints to use
    LSP_PORT = lsp_port
    REST_PORT = rest_port

    def start_java_server() -> subprocess.Popen:
        """Start the Java ServerLauncher which runs both the LSP and the REST server."""
        logger.info(f"Starting Java server (LSP on port {LSP_PORT}, REST on port {REST_PORT})...")
        java_rest_server_command = [
            JAVA_PATH,
        ]

        if args.debug and ensure_port_available(JAVA_DEBUG_PORT_LSP, "the Java LSP debug agent"):
            java_rest_server_command.append(
                f"-agentlib:jdwp=transport=dt_socket,server=y,suspend=n,address=127.0.0.1:{JAVA_DEBUG_PORT_LSP}"
            )
            logger.info(f"Java debug agent listening on 127.0.0.1:{JAVA_DEBUG_PORT_LSP}")

        java_rest_server_command.extend([
            "-jar",
            BPMN4S_GEN,
            "--rest-server",
            "--lsp-port",
            str(LSP_PORT),
            "--rest-port",
            str(REST_PORT),
            "--repository-path",
            REPOSITORY_PATH_ARG,
            "--output-path",
            TEMP_PATH,
            "--web-path",
            WEB_PATH,
            "--server-path",
            SERVER_PATH,
        ])

        logger.debug(f"LSP command: {' '.join(java_rest_server_command)}")
        logger.debug(f"Using JAVA_PATH: {JAVA_PATH}")

        proc = subprocess.Popen(
            java_rest_server_command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )

        # Forward LSP subprocess stdout/stderr to our logger in background threads
        def _pipe_reader(pipe, level, prefix):
            """Read lines from a subprocess pipe and log them."""
            try:
                for line in pipe:
                    line = line.rstrip("\n\r")
                    if line:
                        logger.log(level, "%s: %s", prefix, line)
            except Exception:
                pass

        threading.Thread(
            target=_pipe_reader,
            args=(proc.stdout, logging.DEBUG, "LSP stdout"),
            daemon=True,
        ).start()
        threading.Thread(
            target=_pipe_reader,
            args=(proc.stderr, logging.DEBUG, "LSP stderr"),
            daemon=True,
        ).start()

        # Give LSP subprocess time to start and listen on socket
        logger.info("Initializing server...")
        time.sleep(2)
        return proc

    if args.dev:
        logger.info(f"Development mode: expecting the Java server on REST port {REST_PORT}, LSP port {LSP_PORT} "
                    f"with output path \"{TEMP_PATH}\"")
        try:
            socket.create_connection(("127.0.0.1", REST_PORT), timeout=2).close()
        except OSError:
            logger.warning(f"No Java server found on 127.0.0.1:{REST_PORT}; start it with the same "
                           f"--output-path, --web-path, --server-path and --repository-path.")
    else:
        lsp_proc = start_java_server()

    # Find a free port for the CPN server (between 5000 and 5009)
    def find_free_server_port(start_port: int = 5000, end_port: int = 5009) -> int:
        """Find a free port in the specified range.

        Uses SO_EXCLUSIVEADDRUSE on Windows to ensure the port is truly available.
        """
        for port in range(start_port, end_port + 1):
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                if sys.platform == "win32":
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                else:
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                s.bind(("0.0.0.0", port))
                s.close()
                return port
            except OSError:
                continue
        logger.error(f"No free ports available between {start_port}-{end_port}. Please close other applications and try again.")
        sys.exit(1)

    port = find_free_server_port()

    logger.info(f"Starting BPMN4S server on http://127.0.0.1:{port}/")
    url = f"http://127.0.0.1:{port}/"
    # Open browser after a short delay to ensure server is ready
    def open_browser(url: str, delay: float = 1.5) -> None:
        time.sleep(delay)
        try:
            webbrowser.open_new_tab(url)
            logger.debug(f"Opened browser to {url}")
        except Exception as e:
            logger.warning(f"Could not open browser automatically: {e}")
    # only that the browser if index.html exists in the web path, otherwise it will just open a blank page which is not ideal
    
    if os.path.exists(os.path.join(WEB_PATH, "index.html")):
        browser_thread = threading.Thread(target=open_browser, args=(url,), daemon=True)
        browser_thread.start()
    else:
        logger.warning(f"index.html not found in {WEB_PATH}, skipping automatic browser launch.")

    # Setting host = "0.0.0.0" runs it on localhost
    uvicorn.run(app, host="0.0.0.0", port=port, log_level="debug" if args.debug else "warning")
