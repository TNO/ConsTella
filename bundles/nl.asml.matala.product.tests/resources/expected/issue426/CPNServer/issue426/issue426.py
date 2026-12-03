import datetime
import json
import pprint
import argparse
import random
from pathlib import Path

from snakes.nets import *

if __package__ is None or __package__ == '':
    from issue426_TestSCN import TestSCN, Step, Tests, Constraint, CEntry
    from issue426_data import Data
    from issue426_reporting import get_reporting, initialize_reporting, Location, Severity
    from issue426_Simulation import Simulation, simulate
else:
    from .issue426_TestSCN import TestSCN, Step, Tests, Constraint, CEntry
    from .issue426_data import Data
    from .issue426_reporting import get_reporting, initialize_reporting, Location, Severity
    from .issue426_Simulation import Simulation, simulate
import subprocess
import copy
import os

snakes.plugins.load('gv', 'snakes.nets', 'nets')
from nets import *
# from CPNServer.utils import AbstractCPNControl

LINE_FEED = '\n'

def log(level, message):
    timestamp = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]
    sLevel = f"[{level}]" if level else ""
    print(f"[{timestamp}] {sLevel} {message}")


def info(message):
    log('INFO', message)

class issue426Model:
    visitedList = set()
    visitedTList = [[]]
    visitedTProdList = [[]]
    rg_txt = ""

    # test generation data
    sutTypesList = []
    sutVarTransitionMap = {}
    numTestCases = 0
    listOfEnvBlocks = []
    listOfSUTActions = []
    mapOfSuppressTransitionVars = {}
    mapOfTransitionQnames = {}
    map_of_transition_modes = {}
    map_transition_modes_to_name = {}
    constraint_dict = {}
    tr_assert_ref_dict = {}
    map_transition_assert = {}

    # Simulation data
    stepsList = []
    markedIndex = 0
    # Replay scenario data
    map_transition_filter = {}

    def __init__(self):
        self.rg_txt = '@startuml\n'
        self.rg_txt += '[*] --> 0\n'
        self.listOfEnvBlocks = ["Issue426"]
        self.listOfSUTActions = ["Issue426_D_default","Issue426_C_default"]
        self.mapOfSuppressTransitionVars = {}
        self.mapOfTransitionQnames = {'Issue426_D_default': 'issue426.Issue426.D.default','Issue426_C_default': 'issue426.Issue426.C.default'}
        self.n = PetriNet('issue426')
        self.n.globals["Data"] = Data
        self.n.globals.declare("import json")
        self.n.add_place(Place('params'))
        self.n.add_place(Place('Event_01uaof6'))
        self.n.add_place(Place('Event_04j9655'))
        self.n.add_place(Place('Flow_1ew3pv8'))
        self.n.add_place(Place('Flow_11d1u6w'))
        self.n.add_place(Place('Flow_109yqzk'))
        self.n.place('Event_01uaof6').empty()
        self.n.place('Event_01uaof6').add(json.dumps({"id": 1, "counter": 0}))
        self.n.add_transition(PrioritizedTransition('Issue426_D_default@TheRun@RUN@', 0))
        self.n.add_transition(PrioritizedTransition('Issue426_C_default@null@COMPOSE@', 0))
        self.n.add_transition(PrioritizedTransition('Issue426_A_default@null@INTERNAL@', 0))
        self.n.add_transition(PrioritizedTransition('Issue426_B_default@null@INTERNAL@', 0))
        self.n.add_input('Flow_11d1u6w','Issue426_D_default@TheRun@RUN@',Variable('v_Flow_11d1u6w'))
        self.n.add_input('params','Issue426_D_default@TheRun@RUN@',Variable('v_params'))
        self.n.add_input('Flow_1ew3pv8','Issue426_B_default@null@INTERNAL@',Variable('v_Flow_1ew3pv8'))
        self.n.add_input('Event_01uaof6','Issue426_A_default@null@INTERNAL@',Variable('v_Event_01uaof6'))
        self.n.add_input('Flow_109yqzk','Issue426_C_default@null@COMPOSE@',Variable('v_Flow_109yqzk'))
        self.n.add_output('Event_04j9655','Issue426_D_default@TheRun@RUN@', Expression('Data().execute_Issue426_D_default_Event_04j9655(json.loads(v_Flow_11d1u6w, object_pairs_hook=Data().int_keys),json.loads(v_params, object_pairs_hook=Data().int_keys))'))
        self.n.add_output('Flow_109yqzk','Issue426_B_default@null@INTERNAL@', Expression('Data().execute_Issue426_B_default_Flow_109yqzk(json.loads(v_Flow_1ew3pv8, object_pairs_hook=Data().int_keys))'))
        self.n.add_output('Flow_1ew3pv8','Issue426_A_default@null@INTERNAL@', Expression('Data().execute_Issue426_A_default_Flow_1ew3pv8(json.loads(v_Event_01uaof6, object_pairs_hook=Data().int_keys))'))
        self.n.add_output('Flow_11d1u6w','Issue426_C_default@null@COMPOSE@', Expression('Data().execute_Issue426_C_default_Flow_11d1u6w(json.loads(v_Flow_109yqzk, object_pairs_hook=Data().int_keys))'))
        self.n.add_output('params','Issue426_C_default@null@COMPOSE@', Expression('Data().execute_Issue426_C_default_params(json.loads(v_Flow_109yqzk, object_pairs_hook=Data().int_keys))'))
        self.stepsList.append(self.n.get_marking())
    
    def loadScenario(self, scenario):
        self.map_transition_filter = scenario
        info('Loaded scenario with ' + str(len(self.map_transition_filter)) + ' steps.')
        self.gotoMarking(0)
    
    def getCurrentMarking(self):
        # print('[INFO] Current Marking: ', self.n.get_marking())
        return self.n.get_marking()
    
    # Deprecated, use gotoMarking
    def saveMarking(self):
        self.markedIndex = len(self.stepsList) - 1
        info('Save petri net marking %s' % (self.markedIndex,))
    
    # Deprecated, use gotoMarking
    def gotoSavedMarking(self):
        info('Setting petri net to saved marking')
        self.gotoMarking(self.markedIndex)
    
    def gotoMarking(self, index):
        info('Setting petri net to marking %s' % (index,))
        self.n.set_marking(self.stepsList[index])
        self.stepsList = self.stepsList[:index + 1]
    
    def fireEnabledTransition(self, choices, cid):
        transition, mode = choices.get(int(cid))
        flow = transition.flow(mode)
        transition.fire(mode)
        # print('[INFO] Transition Fired with ID: ', cid)
        self.stepsList.append(self.n.get_marking())
        return flow
    
    def getEnabledTransitions(self):
        choices = {}
        stepIndex = len(self.stepsList)
        stepFilter = None
        if len(self.map_transition_filter) > 0:
            if str(stepIndex) in self.map_transition_filter:
                stepFilter = self.map_transition_filter[str(stepIndex)]
            else:
                info('End of scenario reached at step: %s' % (stepIndex,))
                return choices
        chidx = 0
        for transition in self.getPNPriorityEnabledTransitions():
            for mode in transition.modes():
                if stepFilter is None or (transition.name == stepFilter['transition'] and mode.dict() == stepFilter['substitution']):
                    choices[chidx] = transition, mode
                    chidx = chidx + 1
        if stepFilter and (len(choices) == 0):
            log('ERROR', 'Scenario step is not available: %s' % (stepIndex,))
            raise RuntimeError('Scenario step is not available: ' + str(stepIndex))
        # print('[INFO] Enabled Transition Choices: ', choices)
        return choices
    
    # Only return the enabled transitions with the highest priority
    def getPNPriorityEnabledTransitions(self):
        priority = None
        priorityTransitions = []
        for transition in self.n.transition():
            if transition.modes():
                if priority is None or transition.priority > priority:
                    priority = transition.priority
                    priorityTransitions = []
                if transition.priority == priority:
                    priorityTransitions.append(transition)
        return priorityTransitions
    
    def generateSCN(self, level = 0, visitedT = None, visitedTP = None):
        if self.numTestCases >= 1:
            # print(' [RG-INFO] Max test cases reached! Terminating path.')
            return
        if level > 300:
            self.visitedTList.append(list(visitedT))
            self.visitedTProdList.append(list(visitedTP))
            self.numTestCases = self.numTestCases + 1
            # print(' [RG-INFO] Depth limit reached! Terminating path.')
            return
        if not visitedT:
            visitedT = []
        if not visitedTP:
            visitedTP = []
    
        enabled_transitions = self.getPNPriorityEnabledTransitions()
        if enabled_transitions:
            currM = self.n.get_marking()
            for t in enabled_transitions:
                for m in t.modes():
                    visitedT.append((0,t,m))
                    visitedTP.append(t.flow(m)[1])
                    t.fire(m)
                    self.n.get_marking()
                    self.generateSCN(level + 1, visitedT.copy(), visitedTP.copy())
                    del visitedT[-1]
                    del visitedTP[-1]
                    self.n.set_marking(currM)
        else:
            # print('[RG-INFO] Dead marking found.')
            self.visitedTList.append(list(visitedT))
            self.visitedTProdList.append(list(visitedTP))
            self.numTestCases = self.numTestCases + 1
            return
    
    # Helpers to support JSON Reachability Graph #
    def _reachabilityJsonValue(self, value):
        """Convert model data to values supported by the JSON format."""
        if value is None or isinstance(value, (bool, int, float)):
            return value
    
        if isinstance(value, str):
            try:
                return json.loads(value)
            except (json.JSONDecodeError, TypeError):
                return value
    
        if isinstance(value, dict):
            return {
                str(key): self._reachabilityJsonValue(item)
                for key, item in value.items()
            }
    
        if isinstance(value, (list, tuple, set)):
            return [self._reachabilityJsonValue(item) for item in value]
    
        if hasattr(value, 'dict') and callable(value.dict):
            try:
                return self._reachabilityJsonValue(value.dict())
            except (TypeError, ValueError):
                pass
    
        return str(value)
    
    def _reachabilityMultisetToJson(self, multiset):
        """Convert a SNAKES multiset to a JSON array, preserving tokens."""
        try:
            tokens = multiset.items()
        except (AttributeError, TypeError):
            try:
                tokens = list(multiset)
            except TypeError:
                tokens = [multiset]
    
        return [self._reachabilityJsonValue(token) for token in tokens]
    
    def _reachabilityMarkingToJson(self, marking):
        """Convert a SNAKES marking to place-name to token-array JSON."""
        return {
            str(place): self._reachabilityMultisetToJson(tokens)
            for place, tokens in marking.items()
        }
    
    def _reachabilityModeToJson(self, mode):
        """Convert a transition substitution to structured input JSON."""
        result = {}
        for variable, value in mode.dict().items():
            name = str(variable)
            if name.startswith('v_'):
                name = name[2:]
            result[name] = self._reachabilityJsonValue(value)
        return result
    
    def _reachabilityEdgeToJson(
            self, graph, source, target, transition, marked, mode,
            produced_flow):
        """Create one LTSVisualizer edge without changing graph traversal."""
        return {
            'id': 'edge-%d' % len(graph['edges']),
            'source': str(source),
            'target': str(target),
            'transition': transition,
            'color': 'darkorange' if marked else None,
            'inputs_raw': str(mode),
            'inputs': self._reachabilityModeToJson(mode),
            'outputs_raw': str(produced_flow),
            'outputs': self._reachabilityFlowToJson(produced_flow)
        }
    
    def _writeReachabilityJson(self, writer, graph):
        """Write rg.json next to the PlantUML file when writer has a path."""
        writer_name = getattr(writer, 'name', None)
        if not isinstance(writer_name, (str, os.PathLike)):
            log('RG-WARN', 'Cannot create JSON graph: writer has no file path.')
            return None
    
        puml_path = Path(writer_name)
        json_path = puml_path.with_suffix('.json')
        with open(json_path, 'w', encoding='utf-8') as json_writer:
            json.dump(graph, json_writer, indent=2, ensure_ascii=False)
            json_writer.write('\n')
        info("Created %s" % (json_path,))
        return json_path
    
    def _reachabilityFlowToJson(self, flow):
        """Convert a SNAKES produced flow to place-name to token-array JSON."""
        return {
            str(place): self._reachabilityMultisetToJson(tokens)
            for place, tokens in flow.items()
        }
    # End of Helpers to support JSON Reachability Graph #
    
    def generateReachabilityGraph(self, writer, state_space = None, currIndex = 0, level = 0, json_graph=None):
        nrOfDependencies = 0
        initial = not state_space
        if initial:
            writer.write('@startuml\n')
            initial_marking = self.n.get_marking()
            state_space = [initial_marking]
            json_graph = {
                'format': 'ltsvisualizer',
                'version': 1,
                'type': 'graph',
                'metadata': {
                    'title': 'State space',
                    'stateCount': 0,
                    'transitionCount': 0
                },
                'nodes': [{
                    'id': '0',
                    'marking_raw': str(initial_marking),
                    'marking': self._reachabilityMarkingToJson(
                        initial_marking
                    )
                }],
                'edges': []
            }
        elif level > 300:
            writer.write('(%s) #red\n' % (currIndex,))
            log('RG-INFO', 'Depth limit reached! Terminating path.')
            return nrOfDependencies
        elif len(state_space) > 1000:
            writer.write('(%s) #red\n' % (currIndex,))
            log('RG-INFO', 'State-space limit reached! Terminating path.')
            return nrOfDependencies
    
        enabledTransitions = self.getPNPriorityEnabledTransitions()
        if enabledTransitions:
            mark = len([t for t in self.n.transition() if t.modes()]) != len(enabledTransitions)
            currMarking = state_space[currIndex]
            for transition in enabledTransitions:
                transitionLabel = transition.name.split('_default@')[0]
                for mode in transition.modes():
                    writer.write("'Transition Inputs: %s\n" % (mode))
                    writer.write("'Marking (State): %s\n" % (self.n.get_marking()))
                    produced_flow = transition.flow(mode)[1]
                    transition.fire(mode)
                    nextMarking = self.n.get_marking()
                    if nextMarking in state_space:
                        nextIndex = state_space.index(nextMarking)
                        writer.write('(%s) -%s-> (%s): %s\n' % (currIndex, "[#darkorange]" if mark else "", nextIndex, transitionLabel))
                        json_graph['edges'].append(
                            self._reachabilityEdgeToJson(
                                json_graph,
                                currIndex,
                                nextIndex,
                                transitionLabel,
                                mark,
                                mode,
                                produced_flow
                            )
                        )
                        nrOfDependencies += 1
                    else:
                        nextIndex = len(state_space)
                        state_space.append(nextMarking)
                        writer.write('(%s) -%s-> (%s): %s\n' % (currIndex, "[#darkorange]" if mark else "", nextIndex, transitionLabel))
                        json_graph['nodes'].append({
                            'id': str(nextIndex),
                            'marking_raw': str(nextMarking),
                            'marking': self._reachabilityMarkingToJson(
                                nextMarking
                            )
                        })
                        json_graph['edges'].append(
                            self._reachabilityEdgeToJson(
                                json_graph,
                                currIndex,
                                nextIndex,
                                transitionLabel,
                                mark,
                                mode,
                                produced_flow
                            )
                        )
                        nrOfDependencies += 1 + self.generateReachabilityGraph(writer, state_space, nextIndex, level + 1, json_graph)
                    self.n.set_marking(currMarking)
    
        if initial:
            writer.write('title State space: %d nodes and %d edges\n' % (len(state_space), nrOfDependencies))
            writer.write('@enduml\n')
            json_graph['metadata']['stateCount'] = len(json_graph['nodes'])
            json_graph['metadata']['transitionCount'] = len(
                json_graph['edges']
            )
            self._writeReachabilityJson(writer, json_graph)
        return nrOfDependencies
    
    def initializeTestGeneration(self):
        self.sutVarTransitionMap = {}
        # map_of_transition_modes = {}
        for entry in self.visitedTList:
            if entry:
                for step in entry:
                    self.map_of_transition_modes.setdefault(step[1].name, []).append(step[2])
        # map_transition_modes_to_name = {}
        cnt = 0
        for k,v in self.map_of_transition_modes.items():
            # print(k)
            cnt = 0
            # modes = set(v)
            for elm in v: # modes
                # print(elm)
                elm_repr = elm.__repr__()
                mode_key = k + "_" + elm_repr
                if mode_key in self.map_transition_modes_to_name:
                    log('WARN', 'Duplicate modes detected for same transition.')
                    log('', mode_key)
                    log('WARN', 'References to the above transitions are ambiguous!')
                    get_reporting().warning("Duplicate modes detected for same transition, Check References in Details", details=f"{k}_{str.join(LINE_FEED,[str(s) for s in elm.items()])}")
                self.map_transition_modes_to_name[mode_key] = k + "_" + str(cnt)
                # self.map_transition_modes_to_name[k + "_" + pprint.pformat(elm.items(), width=60, compact=True,depth=5)] = k + "_" + str(cnt)
                cnt = cnt + 1
        _txt = []
        constraint_list = []
        # tr_assert_ref_dict = {}
        # map_transition_assert = {}
        self.map_transition_assert = {'Issue426_C_default@null@COMPOSE@': ['params']}
    
    def generateTestCases(self):
        idx = 0
        _tests = Tests()
        
        for i, entry in enumerate(pn.visitedTList):
            # txt = ''
            if entry:
                _test_scn = TestSCN(pspec_path, self.map_transition_assert, self.constraint_dict, self.tr_assert_ref_dict)
                idx = idx + 1
                for j, step in enumerate(entry):
                    try:
                        stp = step[1].name + "_" + step[2].__repr__()
                        step_txt = self.map_transition_modes_to_name[stp]
                        step_txt_base = step_txt.rsplit("_",1)[0].split("@",1)[0]
                        if step_txt_base in self.listOfSUTActions:
                            # if not step_txt.split("_")[0] in self.listOfEnvBlocks:
                                # _step = Step(step_txt.rsplit("_",1)[0].split("@",1)[0] in self.listOfSUTActions)
                            # else:
                                # _step = Step(False)
                            _step = Step(False)
                            _step.step_name = step_txt
                            for x,y in step[2].dict().items():
                                _step.input_data[x.replace("v_", "", 1)] = json.dumps(json.loads(y), indent=4, sort_keys=True)
                            for x,y in self.visitedTProdList[i][j].items():
                                for z in y.items():
                                    #if step_txt_base in self.mapOfSuppressTransitionVars:
                                    #    if x not in self.mapOfSuppressTransitionVars[step_txt_base]:
                                    #        _step.output_data[x] = json.dumps(json.loads(z), indent=4, sort_keys=True)
                                    #else:
                                    _step.output_data[x] = json.dumps(json.loads(z), indent=4, sort_keys=True)
                            if step_txt_base in self.mapOfSuppressTransitionVars:
                                _step.output_suppress = self.mapOfSuppressTransitionVars[step_txt_base]
                            _test_scn.step_list.append(_step)
                    except Exception as e:
                        log('ERROR', f"Error processing step {j}: {e}")
                        import traceback
                        traceback.print_exc()
                        raise
                _test_scn.compute_dependencies()
                _test_scn.generate_viz(i, output_dir=p.plantuml_dir)
                _test_scn.generateJSON(i, entry, output_dir=p.tspec_dir)
                _test_scn.generateTSpec(i, pn.sutTypesList, pn.sutVarTransitionMap, pn.mapOfTransitionQnames, output_dir=p.tspec_dir)
                _tests.list_of_test_scn.append(_test_scn)
    
    def chunkstring(self, string, length):
        return (string[0+i:length+i] for i in range(0, len(string), length))
        
    def determineInterfacePlaces(self):
        intfP = InterfacePlaces()
        for p in self.n.place():
            if not self.n.pre([str(p)]):
                # print(" - " + str(p) + " -> source")
                intfP.input.append(str(p))
            if not self.n.post([str(p)]):
                # print(" - " + str(p) + " -> dest")
                intfP.output.append(str(p))
        return intfP


class InterfacePlaces:
    def __init__(self):
        self.input = []
        self.output = []


class PrioritizedTransition(Transition):
    def __init__ (self, name, priority=0, guard=None):
        super().__init__(name, guard)
        self.priority = priority

    def priority(self):
        return self.priority
    
    def copy(self, name=None):
        if name is None:
            name = self.name
        return self.__class__(name, self.priority, self.guard.copy())


if __name__ == '__main__':
    # check if there is custom output directory
    parser = argparse.ArgumentParser(
                    prog='ProgramName',
                    description='What the program does',
                    epilog='Text at the bottom of help')
    parser.add_argument("-tsdir","--tspec_dir",
                        type=Path,
                        default="generated_scenarios",
                        help="The directory in which tspec files produced will be saved")
    
    parser.add_argument("-pudir","--plantuml_dir",
                        type=Path,
                        default=os.getcwd(),
                        help="The directory in which plantuml files produced will be saved")
    
    parser.add_argument("-no_sim",
                        type=bool,
                        default=False,
                        help="Disable simulation")

    parser.add_argument("-srfile","--status_report_file",
                        type=Path,
                        default=None,
                        help="The path to where the status report will be saved")

    parser.add_argument("-pspath","--pspec_path",
                        type=str,
                        default="",
                        help="The relatve path to the pspec file to be used for test generation")

    parser.add_argument("-rg","--reachability_graph",
                        action="store_true",
                        default=False,
                        help="Enable generation of reachability graph")

    p = parser.parse_args()
    p.tspec_dir.mkdir(exist_ok=True)
    p.plantuml_dir.mkdir(exist_ok=True)
    status_report_file = p.status_report_file if p.status_report_file != None else p.tspec_dir / "status_report.json"
    status_report_file.parent.mkdir(parents=True, exist_ok=True)
    pspec_path = p.pspec_path
    reporting = initialize_reporting(status_report_file)

    try:
        a = datetime.datetime.now()
        pn = issue426Model()
        info("Loaded CPN model. Starting Generation")
        # pn.n.draw('net-gv-graph.png')
        s = StateGraph(pn.n)
        # s.build()
        # s.draw('test-gv-graph.png')
        # print(" Finished Generation, writing to file.. ")
        # pn.generateScenarios(s,0,[],[],[],0,300)
        sys.setrecursionlimit(400)
        pn.generateSCN()
        info('Num Tests: %s' % (pn.numTestCases,))
        info("SCN Generation Finished.")
        b = datetime.datetime.now()
        # s.goto(0)
        if p.reachability_graph:
            info("Starting Reachability Graph Generation")
            fname = p.plantuml_dir / "rg.plantuml"
            with open(fname, 'w') as f:
                pn.generateReachabilityGraph(f)
                info("Created %s" % (fname,))
            info("Reachability Graph Generation Finished")
        c = datetime.datetime.now()
        info("Starting Test Generation.")
        pn.initializeTestGeneration()
        pn.generateTestCases()
        
        # print('[INFO] Number-of-generated-scenario files: ',len(pn.visitedTList))
        info("Test Generation Finished.")
        d = datetime.datetime.now()
        
        info("Creating Structure and Behavior Views in PlantUML.")
        map_block_uml_txt = {}
        for t in pn.n.transition():
            map_block_uml_txt[t.name.split('_')[0]] = '@startuml\n'
            
        for t in pn.n.transition():
            block_key = t.name.split('_')[0]
            gtxt = map_block_uml_txt.get(block_key)
            if 'json.loads' in t.guard._str:
                cleaned_guard = t.guard._str.replace('json.loads', '').replace(', object_pairs_hook=Data().int_keys', '')
                chunked_lines = list(pn.chunkstring(cleaned_guard, 68))
                gtxt += 'component %s\n' % (t.name)
                if len(chunked_lines) <= 2:
                    gtxt += 'note left of [%s]\n %s\nendnote\n' % (t.name, '\n'.join(list(pn.chunkstring(cleaned_guard, 55))))
                else:
                    gtxt += 'note bottom of [%s]\n %s\nendnote\n' % (t.name, '\n'.join(list(pn.chunkstring(cleaned_guard, 55))))
            else:
                gtxt += 'component %s\n' % (t.name)
                gtxt += 'note right of [%s]\n %s\nendnote\n' % (t.name, t.guard)
            map_block_uml_txt[block_key] = gtxt
            
        for t in pn.n.transition():
            block_key = t.name.split('_')[0]
            gtxt = map_block_uml_txt[block_key]
            for inp in sorted(pn.n.pre(t.name)):
                if 'local' in inp:
                    gtxt += '%s -[#lightgrey]-> [%s]\n' % (inp, t.name)
                else:
                    gtxt += '%s --> [%s]\n' % (inp, t.name)
            for out in sorted(pn.n.post(t.name)):
                if 'local' in out:
                    gtxt += '[%s] -[#lightgrey]-> %s\n' % (t.name, out)
                else:
                    gtxt += '[%s] --> %s\n' % (t.name, out)
            map_block_uml_txt[block_key] = gtxt
        
        for key in map_block_uml_txt:
            txt = map_block_uml_txt[key]
            txt += '@enduml\n'
            map_block_uml_txt[key] = txt
            fname = p.plantuml_dir / (key + ".plantuml")
            with open(fname, 'w') as f:
                f.write(txt)
        info("View Generation Finished.")
        e = datetime.datetime.now()
        info("Time Statistics")
        info("   * Reachability Computation: %s" % (b - a))
        info("   * Reachability PUML Creation: %s" % (c - b))
        info("   * Test Generation: %s" % (d - c))
        info("   * PlantUML View Generation: %s" % (e - d))
        # print("[INFO] Starting Command-Line Simulation.")
        # simulate(pn.n)
        
        #if not p.no_sim:
        #    print('[SIM] Start Simulation? (Y/N) :')
        #    value = input(" Enter Choice: ")
        #    if value == "Y" or value == "y":
        #        os.system('cls')
        #        simulate(pn.n)

    except Exception as e:
        log('ERROR', str(e))
        if not isinstance(e, StatusException):
            get_reporting().exception(message = e.__class__.__name__, exception = e)
    finally:
        info("Saving status_report.json")
        severity = reporting.save()
        info("Saved status_report.json")
        info(f"Exiting with status: {severity.name}")
        exit(1 if severity == Severity.ERROR else 0)
