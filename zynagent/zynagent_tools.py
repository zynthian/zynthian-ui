
import os
import sys
import ast
import copy
import json
import pyliblo3 as liblo
from pathlib import Path

zynthian_target = ("zynthian.lan", 1370)


def configure_zynthian_osc_target(host="zynthian.lan", port=1370):
    global zynthian_target
    zynthian_target = (host, port)


_cuia_param_order = {}  # CUIA name => list of param names in positional order


def execute_zynthian_cuia(action: str, **kwargs):
    """Fires a CUIA into the Zynthian using the OSC interface"""
    print(f"[Zynthian CUIA] {action}, {kwargs}")
    # CUIA params are positional: order them as documented, not as the model emitted them
    order = _cuia_param_order.get(action)
    if order is None:
        generate_zynthian_cuia_tools()
        order = _cuia_param_order.get(action, [])
    args = [kwargs[name] for name in order if name in kwargs]
    args += [v for k, v in kwargs.items() if k not in order]
    liblo.send(zynthian_target, f"/cuia/{action}", *args)


def generate_zynthian_cuia_tools(fix_for_vLLM=False, categories=None) -> list:
    """Analizes the zynthian UI python code and generates compliant JSON schemas
    for the OpenAI Realtime tool calling system.

    Excludes functions completely lacking documentation, but keeps documented
    functions that have no arguments.
    Extracts parameters, required markers, and specialized AI metadata tags
    (AI Context, Relative Changes) for OpenAI.

    categories: Category name or list of category names (docstring "Category:" tag) of the
        CUIAs to include, e.g. ["navigation", "screens"]. CUIAs without a tag belong to "other".
        None (default) includes all the CUIAs.
    """

    if isinstance(categories, str):
        categories = [categories]

    openai_tools = []

    sdir = Path(__file__).resolve().parent
    file_path = f"{sdir}/../zyngui/zynthian_gui.py"

    with open(file_path, "r", encoding="utf-8") as f:
        file_content = f.read()

    tree = ast.parse(file_content)

    def parse_ai_google_docstring(raw_docstring: str) -> tuple:
        """Parses custom Google-style tags tailored for AI Tool optimization."""
        short_description = ""
        extended_ai_context = ""
        category = "other"
        properties = {}
        required_params = []

        lines = [line.strip() for line in raw_docstring.split("\n")]
        if not lines:
            return short_description, properties, required_params, category

        # Get first non-empty line as primary summary
        for line in lines:
            if line:
                short_description = line
                break

        in_args_section = False
        in_ai_context_section = False
        last_param_name = None

        for line in lines:
            # 0. Category tag
            if line.lower().startswith("category:"):
                category = line.split(":", 1)[1].strip().lower() or "other"
                in_args_section = False
                in_ai_context_section = False
                continue
            # 1. Detect custom AI Extended Context Section
            if line.endswith(":") and "ai context" in line.lower():
                in_ai_context_section = True
                in_args_section = False
                continue
            # 2. Detect standard or Keyword Args Section
            elif line.endswith(":") and any(k in line.lower() for k in ["args", "parameters", "params", "keyword"]):
                in_args_section = True
                in_ai_context_section = False
                continue
            # 3. Detect other sections to drop out of parsing modes
            elif line.endswith(":"):
                in_args_section = False
                in_ai_context_section = False
                continue

            # Capture AI Extended Context text blocks
            if in_ai_context_section and line:
                extended_ai_context += " " + line
                continue

            # Process arguments block
            if in_args_section and line:
                # Catch inline Relative Changes tags belonging to the last processed parameter
                if "relative changes:" in line.lower() and last_param_name in properties:
                    relative_spec = line.split(":", 1)[1].strip()
                    properties[last_param_name]["description"] += f" Relative logic: {relative_spec}"
                    continue

                if ":" in line:
                    param_part, desc_part = line.split(":", 1)
                    param_part = param_part.strip()
                    desc_part = desc_part.strip()

                    # Extract parameter name, type, and explicit requirement flags
                    param_name = param_part
                    type_name = "string"
                    is_param_required = False # Default fallback if not tagged

                    # Check for explicit requirement tags
                    if "[required]" in param_part.lower():
                        is_param_required = True
                    elif "[optional]" in param_part.lower():
                        is_param_required = False

                    if "enum[" in param_part and "]" in param_part:
                        enum_list = []
                        for p in param_part.split("enum[")[1].split("]")[0].split(","):
                            enum_list.append(p.strip().strip('"\''))
                    else:
                        enum_list = None

                    # Isolate clean parameter name from types and tags
                    # e.g., "bpm (int) [REQUIRED]" -> clean name becomes "bpm"
                    clean_param_part = param_part
                    if "[" in clean_param_part:
                        clean_param_part = clean_param_part.split("[")[0].strip()

                    if "(" in clean_param_part and ")" in clean_param_part:
                        param_name = clean_param_part.split("(")[0].strip()
                        raw_type = clean_param_part.split("(")[1].split(")")[0].lower()

                        if "int" in raw_type: json_type = "integer"
                        elif "float" in raw_type or "num" in raw_type: json_type = "number"
                        elif "bool" in raw_type: json_type = "boolean"
                        else: json_type = "string"
                        type_name = json_type
                    else:
                        param_name = clean_param_part

                    if param_name not in ("self", "cls", "params") and param_name:
                        last_param_name = param_name  # Track pointer for multi-line modifiers
                        prop = {}
                        prop['type'] = type_name
                        if enum_list:
                            prop['enum'] = enum_list
                        prop['description'] = desc_part or f"Parameter {param_name}"
                        properties[param_name] = prop
                        # Ingest the requirement configuration rule
                        if is_param_required:
                            required_params.append(param_name)

        # Merge base summary with custom AI instructions if present
        full_description = short_description
        if extended_ai_context:
            full_description += " | AI Guidance: " + extended_ai_context.strip()

        return full_description, properties, required_params, category

    def process_method_node(node):
        if not node.name.startswith("cuia_"):
            return None

        raw_docstring = ast.get_docstring(node) or ""
        if not raw_docstring.strip():
            return None

        full_desc, properties, required_params, category = parse_ai_google_docstring(raw_docstring)
        if categories is not None and category not in categories:
            return None

        clean_name = node.name.replace("cuia_", "")
        _cuia_param_order[clean_name] = list(properties)
        if fix_for_vLLM:
            return {
                "type": "function",
                "function": {
                    "name": clean_name,
                    "description": full_desc,
                    "parameters": {
                        "type": "object",
                        "properties": properties,
                        "required": required_params
                    }
                }
            }
        else:
            return {
                "type": "function",
                "name": clean_name,
                "description": full_desc,
                "parameters": {
                    "type": "object",
                    "properties": properties,
                    "required": required_params
                }
            }

    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            for sub_node in node.body:
                if isinstance(sub_node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    schema = process_method_node(sub_node)
                    if schema:
                        openai_tools.append(schema)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            schema = process_method_node(node)
            if schema:
                openai_tools.append(schema)

    #print(f"[Initialization] Zynthian CUIA Tools => {len(str(openai_tools))} bytes\n{get_readable_tools_string(openai_tools)}\n")
    return openai_tools


def get_readable_tools_string(tools_list: list) -> str:

    return json.dumps(tools_list, indent=4, ensure_ascii=False)

    """Compiles the auto-generated OpenAI tools list into a highly readable string layout."""
    if not tools_list:
        return "[Tools List] No tools found or parsed."

    output = []
    output.append("=" * 60)
    output.append(f" DETECTED ZYNTHIAN AI TOOLS ({len(tools_list)} functions found)")
    output.append("=" * 60)

    for idx, tool in enumerate(tools_list, 1):
        name = tool.get("name", "Unknown")
        desc = tool.get("description", "No description provided.")
        params_info = tool.get("parameters", {})
        properties = params_info.get("properties", {})
        required = params_info.get("required", [])

        # Format function signature line: tool_name(param1, param2)
        param_names = []
        for p_name in properties.keys():
            if p_name in required:
                param_names.append(f"*{p_name}*")  # Asterisk marks mandatory fields
            else:
                param_names.append(f"{p_name}?")  # Question mark marks optional fields

        signature = f"{name}({', '.join(param_names)})"

        output.append(f"\n[{idx}] 🛠️  {signature}")
        output.append(f"    Description : {desc}")

        if properties:
            output.append("    Arguments   :")
            for p_name, p_details in properties.items():
                p_type = p_details.get("type", "unknown")
                p_desc = p_details.get("description", "No arg description.")
                req_status = "[REQUIRED]" if p_name in required else "[OPTIONAL]"

                output.append(f"      • {p_name} ({p_type}) {req_status}")
                output.append(f"        └─ {p_desc}")
        else:
            output.append("    Arguments   : None (Bare trigger function)")

    output.append("\n" + "=" * 60)

    # Join all lines with standard line breaks into one single string
    return "\n".join(output)

