# /// script
# requires-python = ">=3.11"
# dependencies = ["frida==17.26.2"]
# ///
"""Read the native command descriptions, with parameter types, from an owned Tableau Desktop process.

Per command: the CommandDescription (LegacyCommandRegistry) id, name, input and output parameters, and the
input spec its Validate declares (Tableau's DumpCommand text: `name` required, `[name]` optional,
`(a | b)` exactly one of, `[(a | b)]` at most one of). A ParameterDescription holds only the id and the name
(bytes 0x10..0x28 are the rest of the name's TString); each parameter's type is registered separately, under
the same id, in ParametersRegistry:
- category: ParametersRegistry::GetType, a ParameterTypeCategory value;
- container: the AbstractParamAdder method that registered it (AddSimple, AddList, ...);
- type: the value type, from the RTTI class name of the parameter's serializer;
- values: for an enum, the strings its serializer reads and writes;
- fields: for a structure, its fields in serialization order, each with the JSON name Tableau's DashedToCamel
  gives it, recursively.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile

import frida

from export_tableau_worksheet_svg import tableau_instance_slot, wait_for_worksheet
from windows_desktop_process import launch_on_private_desktop, temp_root


MODULE_HASHES = {
    "tabdoc.dll": "4e24bcd7b824148f01dae14d9cf4b78e543b66b9e8ea7109320673b744ff1f83",
    "tabpreslayer.dll": "d16947d35e7e7fdd589e8df95771bc8ac1e653a87eff55f00fddd655d0a1a59b",
    "tabcore.dll": "c1514d59aeacccccfb2531a7ec293263b9cd84de72cc1a087f736f0881676e3c",
    "tabcoreplatform.dll": "a5d545a31dd282b6a53f590584b9a54ad714be20851c1857bb3f28b37d9b5f90",
}

# ParameterTypeCategory values as AbstractParamAdder registers them: AddSimple takes the serializer's own
# category (1 for values written as strings, enums included; 2 numbers; 3 bool), AddBag (no serializer) 5,
# AddList 4, AddStructure 6, AddStructureList 7, AddMap 8, AddStructureMap 9.
CONTAINERS = {1: "Simple", 2: "Simple", 3: "Simple", 4: "List", 5: "Bag", 6: "Structure", 7: "StructureList",
              8: "Map", 9: "StructureMap"}
# MSVC type codes of the built-in serializer template arguments.
BUILTIN_TYPES = {"H": "int", "I": "unsigned int", "_J": "__int64", "_K": "unsigned __int64", "M": "float",
                 "N": "double", "_N": "bool"}

SCRIPT = r"""
const tabdoc = Process.getModuleByName('tabdoc.dll');
const core = Process.getModuleByName('tabcore.dll');
const platform = Process.getModuleByName('tabcoreplatform.dll');
const native = (module, name, result, args) => new NativeFunction(module.getExportByName(name), result, args);
const getCommandRegistry = native(tabdoc, '?GetLegacyCommandRegistry@CommandsController@@SAAEAVLegacyCommandRegistry@@XZ', 'pointer', []);
const getParametersRegistry = native(tabdoc, '?GetParametersRegistry@CommandsController@@SAAEAVParametersRegistry@@XZ', 'pointer', []);
const getLegacyCommand = native(tabdoc, '?GetLegacyCommand@LegacyCommandRegistry@@QEBA?AV?$RefCntPtr@VCommand@@VRefCntObject@@@@_K@Z', 'pointer', ['pointer', 'pointer', 'uint64']);
const dumpCommand = native(tabdoc, '?DumpCommand@@YA?AVTString@@V?$RefCntPtr@VCommand@@VRefCntObject@@@@AEBVParametersRegistry@@@Z', 'pointer', ['pointer', 'pointer', 'pointer']);
const dashedToCamel = native(core, '?DashedToCamel@@YA?AVTString@@AEBV1@@Z', 'pointer', ['pointer', 'pointer']);
const stringData = native(platform, '?data@TString@@QEBAPEB_SXZ', 'pointer', ['pointer']);
const stringLength = native(platform, '?length@TString@@QEBAHXZ', 'int', ['pointer']);
const newString = native(platform, '??0TString@@QEAA@PEB_SH@Z', 'pointer', ['pointer', 'pointer', 'int']);
const deleteString = native(platform, '??1TString@@QEAA@XZ', 'void', ['pointer']);

function readString(value) {
    const length = stringLength(value);
    if (length < 0 || length > 1 << 20) throw new Error('Unexpected TString length: ' + length);
    return length ? stringData(value).readUtf16String(length) : '';
}

function takeString(value) {
    const text = readString(value);
    deleteString(value);
    return text;
}

// ParameterDescription (stride 0x28): u32 id at +0, CmdWrapperParameterName (a TString of 0x20) at +8.
function readParameters(vector) {
    const begin = vector.readPointer();
    const end = vector.add(8).readPointer();
    const bytes = end.sub(begin).toInt32();
    const stride = 0x28;
    if (bytes < 0 || bytes % stride !== 0 || bytes > stride * 128) {
        throw new Error('Unexpected ParameterDescription vector size: ' + bytes);
    }
    const result = [];
    for (let offset = 0; offset < bytes; offset += stride) {
        const parameter = begin.add(offset);
        result.push({id: parameter.readU32(), name: readString(parameter.add(8))});
    }
    return result;
}

function readDescriptions(namespaces) {
    const selected = new Set(namespaces);
    const registry = getCommandRegistry();
    const treeHead = registry.readPointer();
    const pending = [treeHead.add(8).readPointer()];
    const seen = new Set();
    const entries = [];
    while (pending.length) {
        const node = pending.pop();
        if (node.equals(treeHead)) continue;
        if (node.isNull() || seen.has(node.toString()) || seen.size >= 128) {
            throw new Error('Invalid LegacyCommandRegistry namespace tree');
        }
        seen.add(node.toString());
        pending.push(node.readPointer(), node.add(0x10).readPointer());
        const namespace = readString(node.add(0x20));
        if (selected.size && !selected.has(namespace)) continue;
        const namespaceRegistry = node.add(0x40).readPointer();
        const listHead = namespaceRegistry.add(0x28).readPointer();
        const visited = new Set();
        for (let item = listHead.readPointer(); !item.equals(listHead); item = item.readPointer()) {
            if (item.isNull() || visited.has(item.toString()) || visited.size >= 8192) {
                throw new Error('Invalid command-description list: ' + namespace);
            }
            visited.add(item.toString());
            const description = item.add(0x30);
            const key = readString(item.add(0x10));
            const name = readString(description.add(0x28));
            const descriptionNamespace = readString(description.add(8));
            if (key !== name || descriptionNamespace !== namespace) {
                throw new Error('CommandDescription does not agree with its registry keys');
            }
            entries.push({
                namespace, name, id: description.readU64().toString(),
                input: readParameters(description.add(0x48)),
                output: readParameters(description.add(0x60)),
            });
        }
    }
    if (!entries.length) throw new Error('No command descriptions were read');
    return entries;
}

// MSVC RTTI: vtable[-1] is the complete object locator; its type descriptor holds the decorated class name.
function className(object) {
    const locator = object.readPointer().sub(8).readPointer();
    const image = locator.sub(locator.add(20).readU32());
    return image.add(locator.add(12).readU32()).add(16).readCString();
}

// Code walking for the enum and structure serializers (x64 only).
function instructions(start, limit) {
    // A function's extent is its RUNTIME_FUNCTION entry in the image's exception directory; a leaf function
    // has none and ends at its first ret.
    const module = Process.findModuleByAddress(start);
    const range = functionRange(module, start.sub(module.base).toUInt32());
    const stop = range === null ? null : module.base.add(range[1]);
    const result = [];
    let address = start;
    for (let i = 0; i < limit && (stop === null || address.compare(stop) < 0); i++) {
        const instruction = Instruction.parse(address);
        result.push(instruction);
        if (stop === null && (instruction.mnemonic === 'ret' || instruction.mnemonic === 'jmp')) break;
        address = instruction.next;
    }
    result.range = [start, stop ?? address];
    return result;
}

const functionTables = new Map();

function functionRange(module, rva) {
    let table = functionTables.get(module.name);
    if (table === undefined) {
        const header = module.base.add(module.base.add(0x3c).readU32());
        const directory = header.add(0x18 + 0x70 + 3 * 8);  // IMAGE_DIRECTORY_ENTRY_EXCEPTION (PE32+)
        const count = directory.add(4).readU32() / 12;
        table = new Uint32Array(module.base.add(directory.readU32()).readByteArray(count * 12));
        functionTables.set(module.name, table);
    }
    let low = 0, high = table.length / 3 - 1;
    while (low <= high) {
        const middle = (low + high) >> 1;
        if (table[middle * 3] > rva) high = middle - 1;
        else if (table[middle * 3 + 1] <= rva) low = middle + 1;
        else return [table[middle * 3], table[middle * 3 + 1]];
    }
    return null;
}

function ripTarget(instruction, operand) {
    return instruction.next.add(operand.value.disp);
}

// Direct calls, and jumps that leave the function (tail calls), to code in the same module.
function directCalls(code, module) {
    const [start, stop] = code.range;
    const targets = [];
    for (const instruction of code) {
        if (!['call', 'jmp'].includes(instruction.mnemonic) || instruction.operands[0].type !== 'imm') continue;
        const target = ptr(instruction.operands[0].value.toString());
        if (instruction.mnemonic === 'jmp' && target.compare(start) >= 0 && target.compare(stop) < 0) continue;
        if (target.compare(module.base) >= 0 && target.compare(module.base.add(module.size)) < 0) targets.push(target);
    }
    return targets;
}

// ParameterTypeSerializer<Enum>::ToString looks the value up in a std::map<int, TString>
// (node: left +0, parent +8, right +0x10, isnil +0x19, key +0x20, value +0x28).
function readEnumMap(address) {
    const head = address.readPointer();
    const size = address.add(8).readU64().toNumber();
    if (head.isNull() || head.add(0x19).readU8() !== 1 || size > 100000) return null;
    const values = [];
    const stack = [];
    let node = head.add(8).readPointer();
    while (values.length <= size && (stack.length || node.add(0x19).readU8() === 0)) {
        while (node.add(0x19).readU8() === 0) { stack.push(node); node = node.readPointer(); }
        node = stack.pop();
        values.push([node.add(0x20).readS32(), readString(node.add(0x28))]);
        node = node.add(0x10).readPointer();
    }
    return values.length === size ? values : null;
}

function enumValues(serializer) {
    const toString = serializer.readPointer().add(2 * 8).readPointer();
    const module = Process.findModuleByAddress(toString);
    const pending = [[toString, 0]];
    const seen = new Set();
    while (pending.length) {
        const [start, depth] = pending.shift();
        if (seen.has(start.toString())) continue;
        seen.add(start.toString());
        const code = instructions(start, 80);
        for (const instruction of code) {
            if (instruction.mnemonic !== 'lea') continue;
            const [target, source] = instruction.operands;
            if (target.value !== 'rcx' || source.type !== 'mem' || source.value.base !== 'rip') continue;
            try {
                const values = readEnumMap(ripTarget(instruction, source));
                if (values) return values;
            } catch (e) { /* not a map */ }
        }
        if (depth < 1) for (const callee of directCalls(code, module)) pending.push([callee, depth + 1]);
    }
    return null;
}

// A structure serializer writes each field with SerializeStructure (Parameter, SubStructure, ListStructure, ...),
// passing the field's parameter id in edx. The fields are the registered ids loaded into edx in the first
// function reachable from IStructureSerializer slot 1 that loads any; nested structures are written by
// functions it calls, which are not followed.
function structureFields(serializer, registeredIds) {
    const serialize = serializer.readPointer().add(8).readPointer();
    const module = Process.findModuleByAddress(serialize);
    const pending = [[serialize, 0]];
    const seen = new Set();
    while (pending.length) {
        const [start, depth] = pending.shift();
        if (seen.has(start.toString())) continue;
        seen.add(start.toString());
        const code = instructions(start, 20000);
        const fields = [];
        for (const instruction of code) {
            if (instruction.mnemonic !== 'mov') continue;
            const [target, source] = instruction.operands;
            if (target.type !== 'reg' || target.value !== 'edx' || source.type !== 'imm') continue;
            const id = Number(source.value) >>> 0;
            if (registeredIds.has(id) && !fields.includes(id)) fields.push(id);
        }
        if (fields.length) return fields;
        if (depth < 3) for (const callee of directCalls(code, module)) pending.push([callee, depth + 1]);
    }
    return [];
}

function readTypes(commandIds) {
    const registry = getParametersRegistry();
    const table = registry.readPointer();
    const method = (slot, result, args) => new NativeFunction(table.add(slot * 8).readPointer(), result, args);
    const getNamespaceInfos = method(3, 'void', ['pointer', 'pointer']);
    const getType = method(10, 'int', ['pointer', 'uint']);
    const serializerGetters = {
        1: method(11, 'pointer', ['pointer', 'uint']), 2: method(11, 'pointer', ['pointer', 'uint']),
        3: method(11, 'pointer', ['pointer', 'uint']), 4: method(11, 'pointer', ['pointer', 'uint']),
        8: method(11, 'pointer', ['pointer', 'uint']), 6: method(12, 'pointer', ['pointer', 'uint']),
        7: method(13, 'pointer', ['pointer', 'uint']), 9: method(14, 'pointer', ['pointer', 'uint']),
    };
    // vector<pair<ParameterNamespaceName, vector<ParameterRegistryInfo>>>: pairs of 0x38, infos of 0x28.
    const infos = Memory.alloc(0x18);
    getNamespaceInfos(registry, infos);
    const parameters = [];
    for (let pair = infos.readPointer(); pair.compare(infos.add(8).readPointer()) < 0; pair = pair.add(0x38)) {
        const namespace = readString(pair);
        const end = pair.add(0x28).readPointer();
        for (let info = pair.add(0x20).readPointer(); info.compare(end) < 0; info = info.add(0x28)) {
            parameters.push({id: info.readU32(), namespace, name: readString(info.add(8))});
        }
    }
    const registeredIds = new Set(parameters.map(parameter => parameter.id));
    const enums = {};
    const structures = {};
    const camel = Memory.alloc(0x20);
    const dashed = Memory.alloc(0x20);
    for (const parameter of parameters) {
        parameter.category = getType(registry, parameter.id);
        const getter = serializerGetters[parameter.category];
        const serializer = getter ? getter(registry, parameter.id) : NULL;
        parameter.serializer = serializer.isNull() ? null : className(serializer);
        if (parameter.serializer?.startsWith('.?AV?$ParameterTypeSerializer@W4') && !(parameter.serializer in enums)) {
            enums[parameter.serializer] = enumValues(serializer);
        }
        if (parameter.serializer?.startsWith('.?AV?$StructSerializer@') && !(parameter.serializer in structures)) {
            structures[parameter.serializer] = structureFields(serializer, registeredIds);
        }
        const characters = Memory.allocUtf16String(parameter.name);
        newString(dashed, characters, parameter.name.length);
        dashedToCamel(camel, dashed);
        deleteString(dashed);
        parameter.camel = takeString(camel);
    }
    const commandRegistry = getCommandRegistry();
    const inputSpecs = {};
    for (const id of commandIds) {
        const command = Memory.alloc(8);
        getLegacyCommand(commandRegistry, command, uint64(id));
        if (command.readPointer().isNull()) throw new Error('No legacy command for id ' + id);
        // DumpCommand takes the RefCntPtr<Command> by value and releases the reference handed to it.
        const text = Memory.alloc(0x20);
        dumpCommand(text, command, registry);
        inputSpecs[id] = takeString(text).trim();
    }
    return {parameters, enums, structures, inputSpecs};
}

rpc.exports.read = (namespaces) => {
    const entries = readDescriptions(namespaces);
    return {entries, ...readTypes(entries.map(entry => entry.id))};
};
"""

INPUT_SPEC = re.compile(r"\[\(([^()\[\]]+)\)\]|\(([^()\[\]]+)\)|\[([^()\[\] ]+)\]|([^()\[\] ]+)")


def value_type(serializer):
    """The value type in a serializer's RTTI class name (ParameterTypeSerializer<T>, StructSerializer<T>), and
    whether it is an enum (MSVC W4)."""
    if serializer == ".?AVTStringSerializer@@":
        return "TString", False
    match = re.fullmatch(r"\.\?AV\?\$ParameterTypeSerializer@(.+)@@", serializer)
    if match:
        argument = match.group(1)
        if argument in BUILTIN_TYPES:
            return BUILTIN_TYPES[argument], False
        named = re.fullmatch(r"(W4|V)([A-Za-z_]\w*)((?:@[A-Za-z_]\w*)*)@@", argument)
        if named:
            scopes = list(filter(None, named.group(3).split("@")))
            return "::".join(reversed([named.group(2), *scopes])), named.group(1) == "W4"
        return argument, False
    for pattern in (r"\.\?AV\?\$StructSerializer@V\?\$RefCntPtr@\$\$CBV(\w+)@@VRefCntObject@@@@.*",
                    r"\.\?AV\?\$StructSerializer@V\?\$RefCntPtr@V(\w+)@@VRefCntObject@@@@V1@@@",
                    r"\.\?AV\?\$StructSerializer@V(\w+)@@V1@@@"):
        match = re.fullmatch(pattern, serializer)
        if match:
            return match.group(1), False
    return serializer, False


def parse_input_spec(text):
    """DumpCommand's input spec: name required, [name] optional, (a | b) exactly one, [(a | b)] at most one."""
    spec = {"text": text, "required": [], "optional": [], "oneOf": [], "atMostOneOf": []}
    if INPUT_SPEC.sub("", text).strip():
        raise RuntimeError(f"Unexpected DumpCommand input spec: {text!r}")
    for match in INPUT_SPEC.finditer(text):
        at_most_one, one_of, optional, required = match.groups()
        if at_most_one or one_of:
            group = [name.strip() for name in (at_most_one or one_of).split("|")]
            spec["atMostOneOf" if at_most_one else "oneOf"].append(group)
        else:
            spec["optional" if optional else "required"].append(optional or required)
    return spec


class Catalogue:
    def __init__(self, data):
        self.parameters = {row["id"]: row for row in data["parameters"]}
        self.by_name = {row["name"]: row for row in data["parameters"]}
        if len(self.by_name) != len(self.parameters):
            raise RuntimeError("ParametersRegistry names are not unique")
        self.enums = data["enums"]
        self.fields = data["structures"]
        self.structures = {}

    def describe(self, parameter):
        """A parameter with its registered type; the fields of a structure type go to self.structures."""
        row = self.parameters[parameter["id"]]
        described = {**parameter, "category": row["category"], "container": CONTAINERS[row["category"]]}
        if row["serializer"] is None:
            return described
        described["type"], enum = value_type(row["serializer"])
        if enum:
            # null: the serializer's ToString does not read a std::map<int, TString> this probe can find.
            values = self.enums[row["serializer"]]
            described["values"] = None if values is None else [name for _, name in values]
        fields = self.fields.get(row["serializer"])
        if fields is not None and described["type"] not in self.structures:
            self.structures[described["type"]] = []
            # null: no registered field id is loaded in the serializer's code (a hand-written serializer).
            self.structures[described["type"]] = [
                self.describe({"id": field, "name": self.parameters[field]["name"],
                               "jsonName": self.parameters[field]["camel"]}) for field in fields] or None
        return described


def inspect_registry(tableau, workbook, sheet, namespaces):
    for module, expected in MODULE_HASHES.items():
        path = tableau.parent / module
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                raise RuntimeError(f"Unexpected Tableau DLL hash: {path}")
    root = temp_root()
    os.makedirs(root, exist_ok=True)
    with tableau_instance_slot(), tempfile.TemporaryDirectory(prefix="tableau-registry-probe-", dir=root) as directory:
        owned = Path(directory) / workbook.name
        shutil.copy2(workbook, owned)
        process = launch_on_private_desktop([tableau, owned])
        local = Path(os.environ["LOCALAPPDATA"]) / "Tableau"
        discovery = [folder / "ExternalApi" / f"{process.pid}.json" for folder in (local / "Tableau", local)]
        try:
            wait_for_worksheet(process, discovery, sheet)
            session = frida.attach(process.pid)
            script = session.create_script(SCRIPT)
            script.load()
            return script.exports_sync.read(namespaces)
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=8)
            for path in discovery:
                path.unlink(missing_ok=True)


def build_catalogue(data):
    catalogue = Catalogue(data)
    commands = []
    for entry in data["entries"]:
        spec = parse_input_spec(data["inputSpecs"][entry["id"]])
        described = {parameter["name"] for parameter in entry["input"]}
        named = [*spec["required"], *spec["optional"], *(name for group in spec["oneOf"] + spec["atMostOneOf"]
                                                         for name in group)]
        commands.append({
            **entry,
            "input": [catalogue.describe(parameter) for parameter in entry["input"]],
            "output": [catalogue.describe(parameter) for parameter in entry["output"]],
            "inputSpec": spec,
            # Parameters the command's Validate accepts that its CommandDescription does not list.
            "otherInputs": [catalogue.describe({"id": catalogue.by_name[name]["id"], "name": name})
                            for name in dict.fromkeys(named) if name not in described],
        })
    commands.sort(key=lambda row: (row["namespace"], row["name"]))
    return {"commands": commands, "structures": dict(sorted(catalogue.structures.items()))}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("workbook", type=Path)
    parser.add_argument("sheet")
    parser.add_argument("output", type=Path)
    parser.add_argument("--namespace", action="append", default=[])
    parser.add_argument("--tableau", type=Path, default=Path(r"D:\software\Tableau\bin\tableau.exe"))
    args = parser.parse_args()
    if args.workbook.suffix.lower() != ".twbx" or args.output.exists():
        parser.error("Expected a packaged test workbook and a new output path.")
    data = inspect_registry(args.tableau.resolve(strict=True), args.workbook.resolve(strict=True),
                            args.sheet, args.namespace)
    catalogue = build_catalogue(data)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(catalogue, stream, indent=1)
    print(f"Read {len(catalogue['commands'])} native command descriptions and {len(catalogue['structures'])} "
          f"structure types into {args.output.resolve()}")


if __name__ == "__main__":
    main()
