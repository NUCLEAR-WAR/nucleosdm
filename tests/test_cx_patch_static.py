# Copyright 2026 PyHSS contributors
# SPDX-License-Identifier: AGPL-3.0-or-later
import ast
from pathlib import Path
src = Path(__file__).resolve().parents[1] / "lib" / "cx.py"
text = src.read_text()
module = ast.parse(text)
mar = next(node for cls in module.body if isinstance(cls, ast.ClassDef) for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == "mar")
segment = ast.get_source_segment(text, mar)
assert "digest_username=canonical" in segment
assert "self.avp(1,digest_username if scheme=='SIP Digest' else private)" in segment
assert "f'{digest_username}:{realm}:{secret}'" in segment
# One lookup rule (CxRepository.lookup_target): no service_type gate in MAR.
assert "digest_bootstrap_requires_fixed_voice" not in segment
assert "service_type" not in segment
assert "lookup_name_cannot_select_aka" in segment
print("Cx MAR canonical-identity static checks passed")
