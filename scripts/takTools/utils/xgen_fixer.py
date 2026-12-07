"""XGen (.xgen) file and Maya scene diagnostic / repair / utility module."""

import argparse
from dataclasses import dataclass, field
from datetime import datetime
import math
import os
import re
import shutil
import sys
from typing import Dict, List, Optional, Sequence, Tuple


NON_FINITE_TOKEN_RE = re.compile(
    r'^[+-]?(?:nan(?:\([^)]*\))?|inf(?:inity)?|1\.#(?:qnan|snan|ind|inf))$',
    re.IGNORECASE,
)
SCENE_XGEN_BYTES_RE = re.compile(rb'[^\x00-\x1f"\'<>|*?]+\.xgen', re.IGNORECASE)

VALID_RENDERER_BLOCKS = {'GLRenderer', 'RendermanRenderer', 'FileRenderer'}
PATH_ATTR_KEYS = {
    'xgDataPath',
    'xgProjectPath',
    'pointDir',
    'mapDir',
    'controlMapDir',
    'regionMap',
    'cacheFileName',
    'exportDir',
}
MAP_EXPR_RE = re.compile(r"map\(\s*(['\"])(.*?)\1\s*\)")
WIDTH_EXPR_RE = re.compile(r'^(\$a\s*=\s*)([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)(.*)$', re.DOTALL)

EXPRESSION_PRESETS: Dict[str, str] = {
    'Mask': (
        '$assignPercent = 100; #0, 100\n'
        'rand() < $assignPercent/100.0 ? 1 : 0'
    ),
    'Amount': (
        '$onOff = 1; #0, 1\n'
        '$min = 0.0; #0.0, 10.0\n'
        '$max = 1.0; #0.0, 10.0\n'
        '$seed = 4; #0, 10\n'
        'rand($min, $max, $seed) * $onOff'
    ),
    'Noise Frequency': (
        '$defaultFrequency = 1.0; #0.0, 5.0\n'
        '$strayFrequency = 0.5000; #0.0, 5.0\n'
        '$seed = 5; #0, 10\n'
        'stray() ? rand(0.0, $strayFrequency, $seed) : rand(0.0, $defaultFrequency, $seed)'
    ),
    'Noise Magnitude': (
        '$defaultMagnitude = 1.0; #0.0, 5.0\n'
        '$strayMagnitude = 5.0000; #0.0, 10.0\n'
        '$seed = 5; #0, 10\n'
        'stray() ? rand(0.0, $strayMagnitude, $seed) : rand(0.0, $defaultMagnitude, $seed)'
    ),
}


@dataclass
class GuideBlock:
    """Represents a single guide entry inside a Patch/Guides block."""

    description: str
    patch_name: str
    guide_id: str
    start_line: int  # 1-based inclusive
    end_line: int  # 1-based inclusive
    declared_cvs: int
    actual_cv_lines: int
    reasons: List[str] = field(default_factory=list)
    bad_lines: List[Tuple[int, str]] = field(default_factory=list)


@dataclass
class CountMismatch:
    """Mismatch between declared header count and actual parsed guide count."""

    description: str
    header_type: str  # 'Patches' or 'Guides'
    line_no: int
    declared: int
    actual: int


@dataclass
class PathEntry:
    """Recorded xgProjectPath / xgDataPath entry in an .xgen file."""

    line_no: int
    section: str  # 'Palette' or 'Description:<name>'
    attr_name: str  # 'xgProjectPath' or 'xgDataPath'
    value: str
    exists: bool


@dataclass
class RendererBlockInfo:
    """Invalid/non-standard Renderer block found in an .xgen file (e.g. SculptRenderer)."""

    name: str
    start_line: int  # 1-based inclusive
    end_line: int  # 1-based inclusive


@dataclass
class IssueItem:
    """Single diagnostic finding."""

    severity: str  # 'ERROR', 'WARNING', 'INFO'
    code: str
    message: str
    line_no: Optional[int] = None


@dataclass
class XGenFileReport:
    """Complete diagnostic report for an .xgen palette file."""

    file_path: str
    exists: bool
    has_bom: bool = False
    line_ending: str = 'LF'
    palette_name: str = ''
    palette_parent: str = ''
    descriptions: List[str] = field(default_factory=list)
    total_guides_by_desc: Dict[str, int] = field(default_factory=dict)
    invalid_guides: List[GuideBlock] = field(default_factory=list)
    count_mismatches: List[CountMismatch] = field(default_factory=list)
    path_entries: List[PathEntry] = field(default_factory=list)
    invalid_renderer_blocks: List[RendererBlockInfo] = field(default_factory=list)
    invalid_active_renderers: List[Tuple[int, str]] = field(default_factory=list)
    backslash_lines: List[Tuple[int, str]] = field(default_factory=list)
    detected_project_dir: Optional[str] = None
    detected_data_path: Optional[str] = None
    issues: List[IssueItem] = field(default_factory=list)

    @property
    def has_errors(self) -> bool:
        return any(item.severity == 'ERROR' for item in self.issues)

    @property
    def has_warnings(self) -> bool:
        return any(item.severity == 'WARNING' for item in self.issues)


@dataclass
class RepairResult:
    """Result summary produced by repair_xgen_file()."""

    file_path: str
    modified: bool
    backup_path: Optional[str] = None
    removed_guides: List[Tuple[str, str]] = field(default_factory=list)
    zeroed_values: int = 0
    fixed_counts: int = 0
    fixed_paths: int = 0
    fixed_renderers: int = 0
    fixed_backslashes: int = 0
    removed_bom: bool = False
    post_report: Optional[XGenFileReport] = None
    messages: List[str] = field(default_factory=list)


def _is_bad_float_token(token: str) -> bool:
    """Return True when token is NaN, Inf, or non-numeric."""
    stripped = token.strip()
    if not stripped:
        return True
    if NON_FINITE_TOKEN_RE.match(stripped):
        return True
    try:
        value = float(stripped)
    except ValueError:
        return True
    return math.isnan(value) or math.isinf(value)


def _norm_posix(path: str) -> str:
    return path.replace('\\', '/')


def _norm_dir_key(path: str) -> str:
    return os.path.normcase(_norm_posix(path).rstrip('/'))


def _ensure_trailing_slash(path: str) -> str:
    posix = _norm_posix(path)
    return posix if posix.endswith('/') else posix + '/'


def _strip_trailing_slash(path: str) -> str:
    return _norm_posix(path).rstrip('/')


def extract_xfn_from_scene_file(scene_path: str) -> List[str]:
    """Extract referenced .xgen filenames from a Maya .mb or .ma file."""
    if not scene_path or not os.path.isfile(scene_path):
        return []
    with open(scene_path, 'rb') as fp:
        data = fp.read()

    found: List[str] = []
    seen = set()
    for match in SCENE_XGEN_BYTES_RE.findall(data):
        try:
            text = match.decode('utf-8', errors='ignore').strip()
        except Exception:
            continue
        if not text:
            continue
        text = text.lstrip()
        if text.lower().endswith('.xgen'):
            key = os.path.normcase(text)
            if key not in seen:
                seen.add(key)
                found.append(text)
    return found


def find_related_xgen_files(target_path: str) -> Tuple[List[str], List[str]]:
    """
    Resolve target (.xgen, .mb/.ma, or directory) into:
        (existing_xgen_files, missing_xfn_references)
    """
    if not target_path:
        return [], []

    norm_target = os.path.abspath(target_path)
    ext = os.path.splitext(norm_target)[1].lower()

    if os.path.isdir(norm_target):
        files = [
            _norm_posix(os.path.join(norm_target, name))
            for name in sorted(os.listdir(norm_target))
            if name.lower().endswith('.xgen') and os.path.isfile(os.path.join(norm_target, name))
        ]
        return files, []

    if ext == '.xgen':
        return ([_norm_posix(norm_target)] if os.path.isfile(norm_target) else []), []

    if ext in ('.mb', '.ma'):
        scene_dir = os.path.dirname(norm_target)
        scene_stem = os.path.splitext(os.path.basename(norm_target))[0]
        if not os.path.isdir(scene_dir):
            return [], []

        xfn_list = extract_xfn_from_scene_file(norm_target)
        matched: List[str] = []
        missing_xfn: List[str] = []
        seen = set()

        for xfn in xfn_list:
            candidate = xfn if os.path.isabs(xfn) else os.path.join(scene_dir, xfn)
            if os.path.isfile(candidate):
                posix = _norm_posix(os.path.abspath(candidate))
                key = os.path.normcase(posix)
                if key not in seen:
                    seen.add(key)
                    matched.append(posix)
            else:
                missing_xfn.append(xfn)

        prefix = scene_stem.lower() + '__'
        for name in sorted(os.listdir(scene_dir)):
            if name.lower().startswith(prefix) and name.lower().endswith('.xgen'):
                full = _norm_posix(os.path.join(scene_dir, name))
                key = os.path.normcase(full)
                if key not in seen and os.path.isfile(full):
                    seen.add(key)
                    matched.append(full)

        if not matched:
            for name in sorted(os.listdir(scene_dir)):
                if name.lower().endswith('.xgen'):
                    full = _norm_posix(os.path.join(scene_dir, name))
                    if os.path.isfile(full):
                        matched.append(full)

        return matched, missing_xfn

    return [], []


def detect_local_xgen_paths(
    xgen_path: str,
    palette_name: str,
    project_dir: Optional[str] = None,
) -> Tuple[Optional[str], Optional[str]]:
    """
    Detect local Maya project root and xgen collection data directory.

    Returns:
        (detected_project_dir_with_slash, detected_data_path_no_trailing_slash)
    """
    candidates: List[str] = []
    seen = set()

    def _add_candidate(path: Optional[str]) -> None:
        if not path:
            return
        abs_p = os.path.abspath(path)
        key = os.path.normcase(abs_p)
        if key not in seen and os.path.isdir(abs_p):
            seen.add(key)
            candidates.append(abs_p)

    if project_dir:
        _add_candidate(project_dir)

    xgen_dir = os.path.dirname(os.path.abspath(xgen_path))
    cur = xgen_dir
    for _ in range(3):
        _add_candidate(cur)
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent

    pal_folder_name = palette_name.replace(':', '__') if palette_name else ''

    # 1. Exact xgen/collections/<palette> match
    if pal_folder_name:
        for root in candidates:
            data_dir = os.path.join(root, 'xgen', 'collections', pal_folder_name)
            if os.path.isdir(data_dir):
                return _ensure_trailing_slash(root), _strip_trailing_slash(data_dir)

    # 2. xgen/collections folder exists (even if palette subfolder missing)
    for root in candidates:
        col_dir = os.path.join(root, 'xgen', 'collections')
        if os.path.isdir(col_dir):
            data_dir = os.path.join(col_dir, pal_folder_name) if pal_folder_name else col_dir
            return _ensure_trailing_slash(root), (_strip_trailing_slash(data_dir) if os.path.isdir(data_dir) else None)

    # 3. workspace.mel marker
    for root in candidates:
        if os.path.isfile(os.path.join(root, 'workspace.mel')):
            return _ensure_trailing_slash(root), None

    # 4. Fallback to xgen_dir
    if os.path.isdir(xgen_dir):
        return _ensure_trailing_slash(xgen_dir), None

    return None, None


def _resolve_xg_data_path_exists(raw_value: str, detected_project_dir: Optional[str]) -> bool:
    """Return True if at least one semicolon-separated xgDataPath entry exists on disk."""
    if not raw_value.strip():
        return False
    for part in raw_value.split(';'):
        part = part.strip()
        if not part:
            continue
        expanded = part
        if '${PROJECT}' in expanded:
            if not detected_project_dir:
                continue
            expanded = expanded.replace('${PROJECT}', _ensure_trailing_slash(detected_project_dir))
        if os.path.isdir(expanded):
            return True
    return False


def _detect_line_ending(raw_bytes: bytes) -> str:
    crlf_count = raw_bytes.count(b'\r\n')
    lf_only_count = raw_bytes.count(b'\n') - crlf_count
    if crlf_count > 0 and lf_only_count > 0:
        return 'MIXED'
    if crlf_count > 0:
        return 'CRLF'
    return 'LF'


def _parse_xgen_lines(
    lines: List[str],
    xgen_path: str,
    has_bom: bool,
    line_ending: str,
    project_dir: Optional[str] = None,
) -> Tuple[XGenFileReport, List[Dict]]:
    """
    Parse .xgen text lines into XGenFileReport and internal patch/guide metadata.

    Returns:
        (report, patch_records)
    """
    report = XGenFileReport(
        file_path=_norm_posix(os.path.abspath(xgen_path)),
        exists=True,
        has_bom=has_bom,
        line_ending=line_ending,
    )

    if has_bom:
        report.issues.append(
            IssueItem(
                severity='WARNING',
                code='UTF8_BOM',
                message='File starts with UTF-8 BOM (can break strict XGen ASCII parsers).',
                line_no=1,
            )
        )

    raw_path_entries: List[Tuple[int, str, str, str]] = []
    patch_records: List[Dict] = []

    current_section = ''
    current_desc_name = ''
    invalid_renderer_name = ''
    invalid_renderer_start = -1

    # Patches / Patch / Guide tracking
    in_patches_block = False
    patches_desc = ''
    patches_header_line = -1
    patches_declared_count = 0
    patches_actual_count = 0

    in_patch = False
    patch_name = ''
    guides_header_line = -1
    guides_declared_count = 0
    guides_actual_count = 0

    in_guide = False
    guide_id = ''
    guide_start_line = -1
    guide_declared_cvs = 0
    guide_actual_cv_lines = 0
    guide_seeing_cvs = False
    guide_reasons: List[str] = []
    guide_bad_lines: List[Tuple[int, str]] = []

    def _finalize_guide(end_line_no: int) -> None:
        nonlocal in_guide, guide_id, guide_start_line, guide_declared_cvs
        nonlocal guide_actual_cv_lines, guide_seeing_cvs, guide_reasons, guide_bad_lines
        if not in_guide:
            return
        if guide_declared_cvs > 0 and guide_actual_cv_lines not in (guide_declared_cvs - 1, guide_declared_cvs):
            guide_reasons.append(f'cv_count_mismatch(declared={guide_declared_cvs}, actual={guide_actual_cv_lines})')
        if guide_reasons:
            dedup_reasons = list(dict.fromkeys(guide_reasons))
            block = GuideBlock(
                description=patches_desc,
                patch_name=patch_name,
                guide_id=guide_id,
                start_line=guide_start_line,
                end_line=end_line_no,
                declared_cvs=guide_declared_cvs,
                actual_cv_lines=guide_actual_cv_lines,
                reasons=dedup_reasons,
                bad_lines=list(guide_bad_lines),
            )
            report.invalid_guides.append(block)
            report.issues.append(
                IssueItem(
                    severity='ERROR',
                    code='INVALID_GUIDE',
                    message=(
                        f"Description '{patches_desc}' patch '{patch_name}' guide id {guide_id} "
                        f"(L{guide_start_line}-L{end_line_no}): {', '.join(dedup_reasons)}"
                    ),
                    line_no=guide_start_line,
                )
            )
        in_guide = False
        guide_id = ''
        guide_start_line = -1
        guide_declared_cvs = 0
        guide_actual_cv_lines = 0
        guide_seeing_cvs = False
        guide_reasons = []
        guide_bad_lines = []

    def _finalize_patch() -> None:
        nonlocal in_patch, patch_name, guides_header_line, guides_declared_count, guides_actual_count
        if not in_patch:
            return
        if guides_header_line != -1:
            patch_records.append(
                {
                    'description': patches_desc,
                    'patch_name': patch_name,
                    'patches_header_line': patches_header_line,
                    'guides_header_line': guides_header_line,
                    'guides_declared': guides_declared_count,
                    'guides_actual': guides_actual_count,
                }
            )
            if guides_declared_count != guides_actual_count:
                report.count_mismatches.append(
                    CountMismatch(
                        description=patches_desc,
                        header_type='Guides',
                        line_no=guides_header_line,
                        declared=guides_declared_count,
                        actual=guides_actual_count,
                    )
                )
                report.issues.append(
                    IssueItem(
                        severity='ERROR',
                        code='GUIDES_COUNT_MISMATCH',
                        message=(
                            f"Description '{patches_desc}' patch '{patch_name}': "
                            f"Guides header declares {guides_declared_count} but found {guides_actual_count}"
                        ),
                        line_no=guides_header_line,
                    )
                )
        in_patch = False
        patch_name = ''
        guides_header_line = -1
        guides_declared_count = 0
        guides_actual_count = 0

    def _finalize_patches_block() -> None:
        nonlocal in_patches_block, patches_desc, patches_header_line
        nonlocal patches_declared_count, patches_actual_count
        if not in_patches_block:
            return
        report.total_guides_by_desc[patches_desc] = patches_actual_count
        if patches_declared_count != patches_actual_count:
            report.count_mismatches.append(
                CountMismatch(
                    description=patches_desc,
                    header_type='Patches',
                    line_no=patches_header_line,
                    declared=patches_declared_count,
                    actual=patches_actual_count,
                )
            )
            report.issues.append(
                IssueItem(
                    severity='ERROR',
                    code='PATCHES_COUNT_MISMATCH',
                    message=(
                        f"Description '{patches_desc}': "
                        f"Patches header declares {patches_declared_count} but found {patches_actual_count}"
                    ),
                    line_no=patches_header_line,
                )
            )
        in_patches_block = False
        patches_desc = ''
        patches_header_line = -1
        patches_declared_count = 0
        patches_actual_count = 0

    for idx, raw_line in enumerate(lines):
        line_no = idx + 1
        line = raw_line.rstrip('\r\n')
        stripped = line.strip()

        if not in_patches_block:
            if invalid_renderer_name:
                if stripped == 'endAttrs':
                    info = RendererBlockInfo(
                        name=invalid_renderer_name,
                        start_line=invalid_renderer_start,
                        end_line=line_no,
                    )
                    report.invalid_renderer_blocks.append(info)
                    report.issues.append(
                        IssueItem(
                            severity='ERROR',
                            code='INVALID_RENDERER_BLOCK',
                            message=(
                                f"Unsupported renderer block '{invalid_renderer_name}' "
                                f"(L{invalid_renderer_start}-L{line_no}); remove to avoid ValueError in XGen UI."
                            ),
                            line_no=invalid_renderer_start,
                        )
                    )
                    invalid_renderer_name = ''
                    invalid_renderer_start = -1
                    current_section = ''
                continue

            if line == 'Palette':
                current_section = 'Palette'
                current_desc_name = ''
                continue
            if line == 'Description':
                current_section = 'Description'
                current_desc_name = ''
                continue
            if line == 'MapTextures':
                current_section = 'MapTextures'
                continue
            if stripped == 'endAttrs':
                current_section = ''
                continue

            if line.startswith('Patches\t'):
                current_section = ''
                tokens = line.split('\t')
                in_patches_block = True
                patches_desc = tokens[1].strip() if len(tokens) > 1 else ''
                try:
                    patches_declared_count = int(tokens[2].strip()) if len(tokens) > 2 else 0
                except ValueError:
                    patches_declared_count = -1
                patches_header_line = line_no
                patches_actual_count = 0
                continue

            if stripped and not line.startswith('\t') and not line.startswith('#'):
                current_section = ''
                if stripped.endswith('Renderer') and stripped not in VALID_RENDERER_BLOCKS:
                    invalid_renderer_name = stripped
                    invalid_renderer_start = line_no
                continue

            if line.startswith('\t'):
                # 1. Active <X>Renderer check
                if line.startswith('\tActive\t'):
                    val = line.split('\t')[-1].strip()
                    if val.endswith('Renderer') and val != 'RendermanRenderer':
                        report.invalid_active_renderers.append((line_no, val))
                        report.issues.append(
                            IssueItem(
                                severity='ERROR',
                                code='INVALID_ACTIVE_RENDERER',
                                message=(
                                    f"Active renderer is '{val}' instead of 'RendermanRenderer'."
                                ),
                                line_no=line_no,
                            )
                        )
                    continue

                # 2. MapTextures backslash check
                if current_section == 'MapTextures':
                    if '\\' in line:
                        report.backslash_lines.append((line_no, 'MapTextures'))
                        report.issues.append(
                            IssueItem(
                                severity='ERROR',
                                code='BACKSLASH_IN_PATH',
                                message='MapTextures path contains backslash (\\); use forward slash (/).',
                                line_no=line_no,
                            )
                        )
                    continue

                # 3. Attribute parsing
                parts = line.split('\t')
                key = parts[1].strip() if len(parts) > 1 else ''
                val = '\t'.join(parts[2:]).lstrip('\t') if len(parts) > 2 else ''

                if current_section == 'Palette':
                    if key == 'name':
                        report.palette_name = val.strip()
                    elif key == 'parent':
                        report.palette_parent = val.strip()
                elif current_section == 'Description':
                    if key == 'name':
                        current_desc_name = val.strip()
                        if current_desc_name and current_desc_name not in report.descriptions:
                            report.descriptions.append(current_desc_name)

                if key in ('xgProjectPath', 'xgDataPath') and current_section in ('Palette', 'Description'):
                    sec_label = 'Palette' if current_section == 'Palette' else f'Description:{current_desc_name}'
                    raw_path_entries.append((line_no, sec_label, key, val.strip()))

                if key in PATH_ATTR_KEYS and '\\' in val:
                    report.backslash_lines.append((line_no, f'attr:{key}'))
                    report.issues.append(
                        IssueItem(
                            severity='ERROR',
                            code='BACKSLASH_IN_PATH',
                            message=f"Attribute '{key}' contains backslash (\\); use forward slash (/).",
                            line_no=line_no,
                        )
                    )
                elif 'map(' in line:
                    for m in MAP_EXPR_RE.finditer(line):
                        if '\\' in m.group(2):
                            report.backslash_lines.append((line_no, 'map_expr'))
                            report.issues.append(
                                IssueItem(
                                    severity='ERROR',
                                    code='BACKSLASH_IN_PATH',
                                    message="Expression map('...') path contains backslash (\\); use forward slash (/).",
                                    line_no=line_no,
                                )
                            )
                            break
                continue
        else:
            # Inside Patches ... endPatches
            if line == 'endPatches':
                _finalize_guide(line_no - 1)
                _finalize_patch()
                _finalize_patches_block()
                continue

            if line.startswith('Patch\t') or line == 'Patch':
                _finalize_guide(line_no - 1)
                _finalize_patch()
                in_patch = True
                patch_name = ''
                guides_header_line = -1
                guides_declared_count = 0
                guides_actual_count = 0
                continue

            if line == 'endObject':
                _finalize_guide(line_no - 1)
                _finalize_patch()
                continue

            if in_patch and not in_guide:
                if line.startswith('\tname\t'):
                    patch_name = line.split('\t')[-1].strip()
                    continue
                if line.startswith('Guides\t'):
                    tokens = line.split('\t')
                    guides_header_line = line_no
                    try:
                        guides_declared_count = int(tokens[2].strip()) if len(tokens) > 2 else 0
                    except ValueError:
                        guides_declared_count = -1
                    guides_actual_count = 0
                    continue

            if line.startswith('\tid\t'):
                _finalize_guide(line_no - 1)
                in_guide = True
                guide_id = line.split('\t')[-1].strip()
                guide_start_line = line_no
                guide_declared_cvs = 0
                guide_actual_cv_lines = 0
                guide_seeing_cvs = False
                guide_reasons = []
                guide_bad_lines = []
                guides_actual_count += 1
                patches_actual_count += 1
                continue

            if in_guide:
                if line.startswith('\tloc\t'):
                    val = line.split('\t')[-1].strip()
                    toks = val.split()
                    if len(toks) != 3 or any(_is_bad_float_token(t) for t in toks):
                        guide_reasons.append('invalid_loc')
                        guide_bad_lines.append((line_no, line))
                elif line.startswith('\tblend\t'):
                    val = line.split('\t')[-1].strip()
                    if _is_bad_float_token(val):
                        guide_reasons.append('invalid_blend')
                        guide_bad_lines.append((line_no, line))
                elif line.startswith('\tinterp\t'):
                    val = line.split('\t')[-1].strip()
                    toks = val.split(':')
                    if not toks or any(_is_bad_float_token(t) for t in toks):
                        guide_reasons.append('invalid_interp')
                        guide_bad_lines.append((line_no, line))
                elif line.startswith('\tCVs\t'):
                    val = line.split('\t')[-1].strip()
                    try:
                        guide_declared_cvs = int(val)
                    except ValueError:
                        guide_declared_cvs = -1
                        guide_reasons.append('invalid_cvs_header')
                        guide_bad_lines.append((line_no, line))
                    guide_seeing_cvs = True
                elif guide_seeing_cvs and stripped:
                    guide_actual_cv_lines += 1
                    toks = stripped.split()
                    if len(toks) != 3:
                        guide_reasons.append('malformed_cv_line')
                        guide_bad_lines.append((line_no, line))
                    elif any(_is_bad_float_token(t) for t in toks):
                        guide_reasons.append('nan_or_inf_cv')
                        guide_bad_lines.append((line_no, line))

    if invalid_renderer_name:
        info = RendererBlockInfo(
            name=invalid_renderer_name,
            start_line=invalid_renderer_start,
            end_line=len(lines),
        )
        report.invalid_renderer_blocks.append(info)
        report.issues.append(
            IssueItem(
                severity='ERROR',
                code='INVALID_RENDERER_BLOCK',
                message=f"Unsupported renderer block '{invalid_renderer_name}' (L{invalid_renderer_start}-L{len(lines)}).",
                line_no=invalid_renderer_start,
            )
        )
    if in_guide:
        _finalize_guide(len(lines))
    if in_patch:
        _finalize_patch()
    if in_patches_block:
        _finalize_patches_block()

    detected_proj, detected_data = detect_local_xgen_paths(
        xgen_path, report.palette_name, project_dir=project_dir
    )
    report.detected_project_dir = detected_proj
    report.detected_data_path = detected_data

    for line_no, sec_label, attr_name, val in raw_path_entries:
        if attr_name == 'xgProjectPath':
            exists = bool(val) and os.path.isdir(val)
        else:
            exists = _resolve_xg_data_path_exists(val, detected_proj)
        report.path_entries.append(
            PathEntry(
                line_no=line_no,
                section=sec_label,
                attr_name=attr_name,
                value=val,
                exists=exists,
            )
        )
        if not exists:
            report.issues.append(
                IssueItem(
                    severity='WARNING',
                    code='BROKEN_PATH',
                    message=f"{sec_label} {attr_name} does not exist locally: {val or '<empty>'}",
                    line_no=line_no,
                )
            )

    onedrive_candidates = [xgen_path, detected_proj or '', detected_data or ''] + [e[3] for e in raw_path_entries]
    if any('onedrive' in p.lower() for p in onedrive_candidates if p):
        report.issues.append(
            IssueItem(
                severity='WARNING',
                code='ONEDRIVE_PATH',
                message='OneDrive path detected in project/file location (can break Maya Documents / XGen sync).',
            )
        )

    return report, patch_records


def diagnose_xgen_file(xgen_path: str, project_dir: Optional[str] = None) -> XGenFileReport:
    """Diagnose an .xgen file for NaN/Inf guides, count mismatches, BOM, renderer, backslash, and path issues."""
    if not xgen_path or not os.path.isfile(xgen_path):
        report = XGenFileReport(file_path=_norm_posix(xgen_path or ''), exists=False)
        report.issues.append(
            IssueItem(severity='ERROR', code='FILE_NOT_FOUND', message=f'File not found: {xgen_path}')
        )
        return report

    with open(xgen_path, 'rb') as fp:
        raw = fp.read()

    has_bom = raw.startswith(b'\xef\xbb\xbf')
    if has_bom:
        raw = raw[3:]
    line_ending = _detect_line_ending(raw)
    text = raw.decode('utf-8', errors='replace')
    lines = text.splitlines(True)

    report, _ = _parse_xgen_lines(lines, xgen_path, has_bom, line_ending, project_dir=project_dir)
    return report


def _backup_file(file_path: str) -> str:
    parent = os.path.dirname(os.path.abspath(file_path))
    stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    backup_dir = os.path.join(parent, '_xgen_fixer_backup', stamp)
    os.makedirs(backup_dir, exist_ok=True)
    dst = os.path.join(backup_dir, os.path.basename(file_path))
    if os.path.exists(dst):
        base, ext = os.path.splitext(os.path.basename(file_path))
        idx = 1
        while os.path.exists(dst):
            dst = os.path.join(backup_dir, f'{base}_{idx}{ext}')
            idx += 1
    shutil.copy2(file_path, dst)
    return _norm_posix(dst)


def _format_target_data_path(
    detected_data_path: str,
    palette_name: str,
    path_mode: str,
    keep_trailing_slash: bool,
) -> str:
    pal_folder = palette_name.replace(':', '__') if palette_name else os.path.basename(detected_data_path.rstrip('/'))
    abs_part = _ensure_trailing_slash(detected_data_path) if keep_trailing_slash else _strip_trailing_slash(detected_data_path)
    var_part = f'${{PROJECT}}xgen/collections/{pal_folder}'
    if keep_trailing_slash:
        var_part += '/'

    if path_mode == 'project_var':
        return var_part
    if path_mode == 'both':
        return f'{var_part};{abs_part}'
    return abs_part


def repair_xgen_file(
    xgen_path: str,
    nan_action: str = 'remove',
    fix_counts: bool = True,
    fix_bom: bool = True,
    fix_paths: bool = True,
    path_mode: str = 'project_var',
    project_dir: Optional[str] = None,
    create_backup: bool = True,
    dry_run: bool = False,
    fix_renderer: bool = True,
    fix_backslashes: bool = True,
) -> RepairResult:
    """Repair a damaged .xgen file."""
    if nan_action not in ('remove', 'zero'):
        raise ValueError(f'Unsupported nan_action: {nan_action}')
    if path_mode not in ('absolute', 'project_var', 'both'):
        raise ValueError(f'Unsupported path_mode: {path_mode}')

    result = RepairResult(file_path=_norm_posix(os.path.abspath(xgen_path)), modified=False)
    if not os.path.isfile(xgen_path):
        result.messages.append(f'File not found: {xgen_path}')
        return result

    with open(xgen_path, 'rb') as fp:
        raw = fp.read()

    has_bom = raw.startswith(b'\xef\xbb\xbf')
    raw_body = raw[3:] if has_bom else raw
    line_ending = _detect_line_ending(raw_body)
    text = raw_body.decode('utf-8', errors='replace')
    lines = text.splitlines(True)

    report, patch_records = _parse_xgen_lines(lines, xgen_path, has_bom, line_ending, project_dir=project_dir)

    lines_to_remove = set()
    removed_by_patch_header: Dict[int, int] = {}
    removed_by_patches_header: Dict[int, int] = {}
    zeroed_count = 0

    guide_to_headers: Dict[Tuple[str, str], Tuple[int, int]] = {}
    for rec in patch_records:
        guide_to_headers[(rec['description'], rec['patch_name'])] = (
            rec['patches_header_line'],
            rec['guides_header_line'],
        )

    for gblock in report.invalid_guides:
        structural_only = any(
            r.startswith('cv_count_mismatch') or r == 'malformed_cv_line' or r == 'invalid_cvs_header'
            for r in gblock.reasons
        )
        should_remove = (nan_action == 'remove') or structural_only
        if should_remove:
            if nan_action == 'zero' and structural_only:
                result.messages.append(
                    f"Guide '{gblock.description}/{gblock.guide_id}' has structural damage ({', '.join(gblock.reasons)}); removing instead of zeroing."
                )
            for ln in range(gblock.start_line, gblock.end_line + 1):
                lines_to_remove.add(ln)
            result.removed_guides.append((gblock.description, gblock.guide_id))
            p_hdr, g_hdr = guide_to_headers.get((gblock.description, gblock.patch_name), (-1, -1))
            if g_hdr != -1:
                removed_by_patch_header[g_hdr] = removed_by_patch_header.get(g_hdr, 0) + 1
            if p_hdr != -1:
                removed_by_patches_header[p_hdr] = removed_by_patches_header.get(p_hdr, 0) + 1
        else:
            for ln, _ in gblock.bad_lines:
                idx = ln - 1
                orig = lines[idx]
                eol = '\r\n' if orig.endswith('\r\n') else ('\n' if orig.endswith('\n') else '')
                body = orig[:-len(eol)] if eol else orig
                if body.startswith('\tloc\t'):
                    prefix, val = body.rsplit('\t', 1)
                    toks = val.split()
                    new_toks = []
                    for ti, tok in enumerate(toks):
                        if _is_bad_float_token(tok):
                            zeroed_count += 1
                            new_toks.append('0' if ti == 2 else '0.0000000000000000e+00')
                        else:
                            new_toks.append(tok)
                    lines[idx] = f"{prefix}\t{' '.join(new_toks)}{eol}"
                elif body.startswith('\tblend\t'):
                    prefix, val = body.rsplit('\t', 1)
                    if _is_bad_float_token(val):
                        zeroed_count += 1
                        lines[idx] = f'{prefix}\t0.0000000000000000e+00{eol}'
                elif body.startswith('\tinterp\t'):
                    prefix, val = body.rsplit('\t', 1)
                    toks = val.split(':')
                    new_toks = []
                    for tok in toks:
                        if _is_bad_float_token(tok):
                            zeroed_count += 1
                            new_toks.append('0.0000000000000000e+00')
                        else:
                            new_toks.append(tok)
                    lines[idx] = f"{prefix}\t{':'.join(new_toks)}{eol}"
                else:
                    toks = body.strip().split()
                    new_toks = []
                    for tok in toks:
                        if _is_bad_float_token(tok):
                            zeroed_count += 1
                            new_toks.append('0.0000000000000000e+00')
                        else:
                            new_toks.append(tok)
                    lines[idx] = f"\t{' '.join(new_toks)}{eol}"

    result.zeroed_values = zeroed_count

    # Fix invalid renderer blocks & Active *Renderer
    fixed_renderers = 0
    if fix_renderer:
        for rblock in report.invalid_renderer_blocks:
            for ln in range(rblock.start_line, rblock.end_line + 1):
                lines_to_remove.add(ln)
            fixed_renderers += 1
        for ln, bad_name in report.invalid_active_renderers:
            idx = ln - 1
            orig = lines[idx]
            eol = '\r\n' if orig.endswith('\r\n') else ('\n' if orig.endswith('\n') else '')
            body = orig[:-len(eol)] if eol else orig
            lines[idx] = body.replace(bad_name, 'RendermanRenderer') + eol
            fixed_renderers += 1
    result.fixed_renderers = fixed_renderers

    # Fix backslash in paths (preserving SeExpr \n escapes!)
    fixed_backslashes = 0
    if fix_backslashes:
        for ln, kind in report.backslash_lines:
            if ln in lines_to_remove:
                continue
            idx = ln - 1
            orig = lines[idx]
            eol = '\r\n' if orig.endswith('\r\n') else ('\n' if orig.endswith('\n') else '')
            body = orig[:-len(eol)] if eol else orig
            if kind == 'MapTextures':
                parts = body.rsplit('\t', 1)
                if len(parts) == 2 and '\\' in parts[1]:
                    lines[idx] = f"{parts[0]}\t{parts[1].replace(chr(92), '/')}{eol}"
                    fixed_backslashes += 1
            elif kind.startswith('attr:'):
                key_name = kind.split(':', 1)[1]
                pos = body.find(key_name)
                if pos != -1:
                    head = body[:pos + len(key_name)]
                    tail = body[pos + len(key_name):]
                    if '\\' in tail:
                        lines[idx] = f"{head}{tail.replace(chr(92), '/')}{eol}"
                        fixed_backslashes += 1
            elif kind == 'map_expr':
                replaced = MAP_EXPR_RE.sub(
                    lambda m: f"map({m.group(1)}{m.group(2).replace(chr(92), '/')}{m.group(1)})",
                    body,
                )
                if replaced != body:
                    lines[idx] = replaced + eol
                    fixed_backslashes += 1
    result.fixed_backslashes = fixed_backslashes

    # Update header counts (Patches / Guides)
    fixed_counts = 0
    if fix_counts or lines_to_remove:
        for rec in patch_records:
            g_hdr = rec['guides_header_line']
            new_cnt = rec['guides_actual'] - removed_by_patch_header.get(g_hdr, 0)
            if rec['guides_declared'] != new_cnt:
                idx = g_hdr - 1
                orig = lines[idx]
                eol = '\r\n' if orig.endswith('\r\n') else ('\n' if orig.endswith('\n') else '')
                parts = orig[:-len(eol)].split('\t') if eol else orig.split('\t')
                if len(parts) >= 3:
                    parts[2] = str(max(0, new_cnt))
                    lines[idx] = '\t'.join(parts) + eol
                    fixed_counts += 1

        patches_actual_by_hdr: Dict[int, int] = {}
        for rec in patch_records:
            p_hdr = rec['patches_header_line']
            patches_actual_by_hdr[p_hdr] = patches_actual_by_hdr.get(p_hdr, 0) + rec['guides_actual']
        for p_hdr, actual_total in patches_actual_by_hdr.items():
            idx = p_hdr - 1
            orig = lines[idx]
            eol = '\r\n' if orig.endswith('\r\n') else ('\n' if orig.endswith('\n') else '')
            parts = orig[:-len(eol)].split('\t') if eol else orig.split('\t')
            if len(parts) >= 3:
                try:
                    declared = int(parts[2].strip())
                except ValueError:
                    declared = -1
                new_total = actual_total - removed_by_patches_header.get(p_hdr, 0)
                if declared != new_total:
                    parts[2] = str(max(0, new_total))
                    lines[idx] = '\t'.join(parts) + eol
                    fixed_counts += 1

    result.fixed_counts = fixed_counts

    # Fix broken paths
    fixed_paths = 0
    if fix_paths:
        for entry in report.path_entries:
            idx = entry.line_no - 1
            orig = lines[idx]
            eol = '\r\n' if orig.endswith('\r\n') else ('\n' if orig.endswith('\n') else '')
            if entry.attr_name == 'xgProjectPath' and report.detected_project_dir:
                if not entry.exists:
                    target_val = _ensure_trailing_slash(report.detected_project_dir)
                    if entry.value != target_val:
                        lines[idx] = f'\txgProjectPath\t\t{target_val}{eol}'
                        fixed_paths += 1
            elif entry.attr_name == 'xgDataPath' and report.detected_data_path:
                keep_slash = entry.section != 'Palette'
                target_val = _format_target_data_path(
                    report.detected_data_path,
                    report.palette_name,
                    path_mode=path_mode,
                    keep_trailing_slash=keep_slash,
                )
                if (not entry.exists or path_mode != 'absolute') and entry.value != target_val:
                    if path_mode == 'absolute' and _norm_dir_key(entry.value) == _norm_dir_key(target_val):
                        continue
                    lines[idx] = f'\txgDataPath\t\t{target_val}{eol}'
                    fixed_paths += 1
    result.fixed_paths = fixed_paths

    bom_or_crlf_changed = fix_bom and (has_bom or line_ending != 'LF')
    any_change = bool(
        lines_to_remove
        or zeroed_count > 0
        or fixed_counts > 0
        or fixed_paths > 0
        or fixed_renderers > 0
        or fixed_backslashes > 0
        or bom_or_crlf_changed
    )

    if not any_change:
        result.post_report = report
        result.messages.append('No issues requiring repair.')
        return result

    out_lines: List[str] = []
    for idx, line in enumerate(lines, 1):
        if idx in lines_to_remove:
            continue
        if fix_bom:
            line = line.rstrip('\r\n') + '\n'
        out_lines.append(line)

    result.removed_bom = bool(fix_bom and has_bom)
    result.modified = True

    if dry_run:
        result.messages.append('Dry-run: changes computed but not written to disk.')
        return result

    if create_backup:
        result.backup_path = _backup_file(xgen_path)
        result.messages.append(f'Backup created: {result.backup_path}')

    new_content = ''.join(out_lines)
    with open(xgen_path, 'w', encoding='utf-8', newline='\n') as fp:
        fp.write(new_content)

    result.post_report = diagnose_xgen_file(xgen_path, project_dir=project_dir)
    result.messages.append(
        f'Repaired {os.path.basename(xgen_path)}: '
        f'removed_guides={len(result.removed_guides)}, '
        f'zeroed_values={result.zeroed_values}, '
        f'fixed_renderers={result.fixed_renderers}, '
        f'fixed_backslashes={result.fixed_backslashes}, '
        f'fixed_counts={result.fixed_counts}, '
        f'fixed_paths={result.fixed_paths}'
    )
    return result


def fix_palette_parent_in_xgen(
    xgen_path: str,
    expected_parent: str,
    create_backup: bool = True,
) -> Dict:
    """Update Palette `parent` field in an .xgen file to match the Maya scene parent transform."""
    if not os.path.isfile(xgen_path):
        raise FileNotFoundError(f'File not found: {xgen_path}')

    with open(xgen_path, 'rb') as fp:
        raw = fp.read()
    if raw.startswith(b'\xef\xbb\xbf'):
        raw = raw[3:]
    lines = raw.decode('utf-8', errors='replace').splitlines(True)

    in_palette = False
    modified = False
    for idx, line in enumerate(lines):
        stripped = line.rstrip('\r\n').strip()
        if line.rstrip('\r\n') == 'Palette':
            in_palette = True
            continue
        if in_palette and stripped == 'endAttrs':
            break
        if in_palette and line.startswith('\tparent'):
            new_line = f'\tparent\t\t\t{expected_parent}\n' if expected_parent else '\tparent\n'
            if line != new_line:
                lines[idx] = new_line
                modified = True
            break

    backup_path = None
    if modified:
        if create_backup:
            backup_path = _backup_file(xgen_path)
        with open(xgen_path, 'w', encoding='utf-8', newline='\n') as fp:
            fp.write(''.join(lines))

    return {
        'file_path': _norm_posix(os.path.abspath(xgen_path)),
        'modified': modified,
        'expected_parent': expected_parent,
        'backup_path': backup_path,
    }


# ---------------------------------------------------------------------------
# Renaming utilities (.xgen + xgen/collections files & folders)
# ---------------------------------------------------------------------------

def _read_xgen_text_lines(xgen_path: str) -> List[str]:
    with open(xgen_path, 'rb') as fp:
        raw = fp.read()
    if raw.startswith(b'\xef\xbb\xbf'):
        raw = raw[3:]
    return raw.decode('utf-8', errors='replace').splitlines(True)


def rename_scalp_mesh_files(
    xgen_path: str,
    old_name: str,
    new_name: str,
    project_dir: Optional[str] = None,
    create_backup: bool = True,
) -> Dict:
    """Rename scalp mesh references inside .xgen and rename matching .ptx/.xuv files in xgen/collections."""
    if not old_name or not new_name or old_name == new_name:
        raise ValueError('Please provide distinct non-empty old_name and new_name.')
    if not os.path.isfile(xgen_path):
        raise FileNotFoundError(f'File not found: {xgen_path}')

    rep = diagnose_xgen_file(xgen_path, project_dir=project_dir)
    lines = _read_xgen_text_lines(xgen_path)

    in_patch = False
    in_map_textures = False
    in_patches_block = False
    replaced_lines = 0

    for idx, line in enumerate(lines):
        body = line.rstrip('\r\n')
        stripped = body.strip()
        if body.startswith('Patches\t'):
            in_patches_block = True
            continue
        if body == 'endPatches':
            in_patches_block = False
            in_patch = False
            continue
        if in_patches_block:
            if body.startswith('Patch\t') or body == 'Patch':
                in_patch = True
                continue
            if body == 'endObject':
                in_patch = False
                continue
            if in_patch and body.startswith('\tname\t'):
                parts = body.rsplit('\t', 1)
                if len(parts) == 2 and parts[1].strip() == old_name:
                    lines[idx] = f'{parts[0]}\t{new_name}\n'
                    replaced_lines += 1
        else:
            if body == 'MapTextures':
                in_map_textures = True
                continue
            if in_map_textures and stripped == 'endAttrs':
                in_map_textures = False
                continue
            if in_map_textures:
                old_shape_prefix = f'{old_name}Shape_'
                new_shape_prefix = f'{new_name}Shape_'
                if old_shape_prefix in body:
                    lines[idx] = body.replace(old_shape_prefix, new_shape_prefix) + '\n'
                    replaced_lines += 1

    backup_path = None
    if replaced_lines > 0:
        if create_backup:
            backup_path = _backup_file(xgen_path)
        with open(xgen_path, 'w', encoding='utf-8', newline='\n') as fp:
            fp.write(''.join(lines))

    renamed_files: List[Tuple[str, str]] = []
    if rep.detected_data_path and os.path.isdir(rep.detected_data_path):
        target_names = {f'{old_name}.ptx', f'{old_name}.xuv'}
        for dp, _, fn in os.walk(rep.detected_data_path):
            for fname in fn:
                if fname in target_names:
                    ext = os.path.splitext(fname)[1]
                    src = os.path.join(dp, fname)
                    dst = os.path.join(dp, f'{new_name}{ext}')
                    if not os.path.exists(dst):
                        os.rename(src, dst)
                        renamed_files.append((_norm_posix(src), _norm_posix(dst)))

    return {
        'xgen_path': _norm_posix(os.path.abspath(xgen_path)),
        'backup_path': backup_path,
        'replaced_lines': replaced_lines,
        'renamed_files': renamed_files,
    }


def rename_description_files(
    xgen_path: str,
    old_name: str,
    new_name: str,
    project_dir: Optional[str] = None,
    create_backup: bool = True,
) -> Dict:
    """Rename a Description inside .xgen and rename its folder under xgen/collections/<palette>/."""
    if not old_name or not new_name or old_name == new_name:
        raise ValueError('Please provide distinct non-empty old_name and new_name.')
    if not os.path.isfile(xgen_path):
        raise FileNotFoundError(f'File not found: {xgen_path}')

    rep = diagnose_xgen_file(xgen_path, project_dir=project_dir)
    lines = _read_xgen_text_lines(xgen_path)

    in_desc = False
    replaced_lines = 0
    for idx, line in enumerate(lines):
        body = line.rstrip('\r\n')
        stripped = body.strip()
        if body == 'Description':
            in_desc = True
            continue
        if in_desc and stripped == 'endAttrs':
            in_desc = False
            continue
        if in_desc and body.startswith('\tname\t'):
            parts = body.rsplit('\t', 1)
            if len(parts) == 2 and parts[1].strip() == old_name:
                lines[idx] = f'{parts[0]}\t{new_name}\n'
                replaced_lines += 1
        elif body.startswith(f'Patches\t{old_name}\t'):
            lines[idx] = body.replace(f'Patches\t{old_name}\t', f'Patches\t{new_name}\t', 1) + '\n'
            replaced_lines += 1

    backup_path = None
    if replaced_lines > 0:
        if create_backup:
            backup_path = _backup_file(xgen_path)
        with open(xgen_path, 'w', encoding='utf-8', newline='\n') as fp:
            fp.write(''.join(lines))

    renamed_folder = None
    if rep.detected_data_path and os.path.isdir(rep.detected_data_path):
        src_dir = os.path.join(rep.detected_data_path, old_name)
        dst_dir = os.path.join(rep.detected_data_path, new_name)
        if os.path.isdir(src_dir) and not os.path.exists(dst_dir):
            os.rename(src_dir, dst_dir)
            renamed_folder = (_norm_posix(src_dir), _norm_posix(dst_dir))

    return {
        'xgen_path': _norm_posix(os.path.abspath(xgen_path)),
        'backup_path': backup_path,
        'replaced_lines': replaced_lines,
        'renamed_folder': renamed_folder,
    }


def rename_collection_files(
    xgen_path: str,
    old_name: str,
    new_name: str,
    project_dir: Optional[str] = None,
    rename_xgen_file: bool = True,
    create_backup: bool = True,
) -> Dict:
    """Rename a Collection (Palette) inside .xgen, its collection folder, and optionally the .xgen filename."""
    if not old_name or not new_name or old_name == new_name:
        raise ValueError('Please provide distinct non-empty old_name and new_name.')
    if not os.path.isfile(xgen_path):
        raise FileNotFoundError(f'File not found: {xgen_path}')

    rep = diagnose_xgen_file(xgen_path, project_dir=project_dir)
    lines = _read_xgen_text_lines(xgen_path)

    in_palette = False
    in_desc = False
    replaced_lines = 0
    old_folder = old_name.replace(':', '__')
    new_folder = new_name.replace(':', '__')

    for idx, line in enumerate(lines):
        body = line.rstrip('\r\n')
        stripped = body.strip()
        if body == 'Palette':
            in_palette = True
            in_desc = False
            continue
        if body == 'Description':
            in_desc = True
            in_palette = False
            continue
        if (in_palette or in_desc) and stripped == 'endAttrs':
            in_palette = False
            in_desc = False
            continue

        if in_palette and body.startswith('\tname\t'):
            parts = body.rsplit('\t', 1)
            if len(parts) == 2 and parts[1].strip() == old_name:
                lines[idx] = f'{parts[0]}\t{new_name}\n'
                replaced_lines += 1
        elif (in_palette or in_desc) and body.startswith('\txgDataPath\t'):
            if old_folder in body:
                new_body = re.sub(
                    rf'(/){re.escape(old_folder)}(/|$|;)',
                    rf'\1{new_folder}\2',
                    body,
                )
                if new_body != body:
                    lines[idx] = new_body + '\n'
                    replaced_lines += 1

    backup_path = None
    if replaced_lines > 0:
        if create_backup:
            backup_path = _backup_file(xgen_path)
        with open(xgen_path, 'w', encoding='utf-8', newline='\n') as fp:
            fp.write(''.join(lines))

    renamed_folder = None
    if rep.detected_data_path and os.path.isdir(rep.detected_data_path):
        parent_col = os.path.dirname(rep.detected_data_path.rstrip('/'))
        src_dir = os.path.join(parent_col, old_folder)
        dst_dir = os.path.join(parent_col, new_folder)
        if os.path.isdir(src_dir) and not os.path.exists(dst_dir):
            os.rename(src_dir, dst_dir)
            renamed_folder = (_norm_posix(src_dir), _norm_posix(dst_dir))

    new_xgen_path = _norm_posix(os.path.abspath(xgen_path))
    if rename_xgen_file:
        base = os.path.basename(xgen_path)
        suffix = f'__{old_folder}.xgen'
        if base.endswith(suffix):
            new_base = base[:-len(suffix)] + f'__{new_folder}.xgen'
            dst_xgen = os.path.join(os.path.dirname(os.path.abspath(xgen_path)), new_base)
            if not os.path.exists(dst_xgen):
                os.rename(xgen_path, dst_xgen)
                new_xgen_path = _norm_posix(dst_xgen)

    return {
        'xgen_path': new_xgen_path,
        'backup_path': backup_path,
        'replaced_lines': replaced_lines,
        'renamed_folder': renamed_folder,
    }


# ---------------------------------------------------------------------------
# Maya scene diagnostics, repair, and scaling (lazy imports)
# ---------------------------------------------------------------------------

def _is_non_finite_seq(values: Sequence[float]) -> bool:
    return any(math.isnan(v) or math.isinf(v) for v in values)


def _get_xgen_scalp_meshes() -> List[str]:
    from maya import cmds

    meshes: List[str] = []
    seen = set()
    for patch in cmds.ls(type='xgmSubdPatch', long=True) or []:
        conns = cmds.listConnections(f'{patch}.geometry', s=True, d=False, shapes=True) or []
        for c in conns:
            long_c = (cmds.ls(c, long=True) or [c])[0]
            if long_c not in seen:
                seen.add(long_c)
                meshes.append(long_c)
    return meshes


def diagnose_maya_scene(degenerate_threshold: float = 0.001) -> Dict:
    """Inspect the currently open Maya scene for XGen errors, guide issues, shaders, and prefs."""
    from maya import cmds
    import xgenm as xg

    scene_path = cmds.file(q=True, sceneName=True) or ''
    workspace = cmds.workspace(q=True, rootDirectory=True) or ''
    xgen_loaded = bool(cmds.pluginInfo('xgenToolkit', q=True, loaded=True))
    imported_palettes = set(xg.palettes() or []) if xgen_loaded else set()

    scene_dir = os.path.dirname(scene_path) if scene_path else workspace
    palettes_info = []
    parent_mismatches = []

    for pal in cmds.ls(type='xgmPalette', long=True) or []:
        pal_short = pal.split('|')[-1]
        xfn = ''
        if cmds.attributeQuery('xfn', node=pal, exists=True):
            xfn = cmds.getAttr(f'{pal}.xfn') or ''
        resolved_xgen = ''
        xgen_exists = False
        if xfn:
            cand = xfn if os.path.isabs(xfn) else os.path.join(scene_dir, xfn)
            if os.path.isfile(cand):
                resolved_xgen = _norm_posix(os.path.abspath(cand))
                xgen_exists = True

        palettes_info.append(
            {
                'node': pal_short,
                'full_path': pal,
                'xfn': xfn,
                'imported': pal_short in imported_palettes,
                'xgen_file_exists': xgen_exists,
                'resolved_xgen_path': resolved_xgen,
            }
        )

        # Check Palette parent mismatch against .xgen
        if xgen_exists:
            parents = cmds.listRelatives(pal, parent=True, fullPath=False) or []
            scene_parent = parents[0] if parents else ''
            rep = diagnose_xgen_file(resolved_xgen)
            if rep.palette_parent != scene_parent:
                parent_mismatches.append(
                    {
                        'palette': pal_short,
                        'scene_parent': scene_parent,
                        'xgen_parent': rep.palette_parent,
                        'xgen_path': resolved_xgen,
                    }
                )

    bad_guides = []
    unassociated_guides = []
    disconnected_guides = []

    for shape in cmds.ls(type='xgmSplineGuide', long=True) or []:
        parents = cmds.listRelatives(shape, parent=True, fullPath=True) or []
        xform = parents[0] if parents else shape
        reasons = []
        diag = None

        make_guides = cmds.listConnections(shape, d=False, type='xgmMakeGuide') or []
        if not make_guides:
            unassociated_guides.append({'transform': xform, 'shape': shape})
        else:
            in_mesh_conns = cmds.listConnections(f'{shape}.inputMesh', d=False) or []
            if not in_mesh_conns:
                disconnected_guides.append(
                    {'transform': xform, 'shape': shape, 'make_guide': make_guides[0]}
                )

        if cmds.attributeQuery('bb1', node=shape, exists=True) and cmds.attributeQuery('bb2', node=shape, exists=True):
            bb1 = cmds.getAttr(f'{shape}.bb1')[0]
            bb2 = cmds.getAttr(f'{shape}.bb2')[0]
            if _is_non_finite_seq(bb1) or _is_non_finite_seq(bb2):
                reasons.append('nan_bbox')
            else:
                dx = bb2[0] - bb1[0]
                dy = bb2[1] - bb1[1]
                dz = bb2[2] - bb1[2]
                diag = math.sqrt(dx * dx + dy * dy + dz * dz)
                if diag < degenerate_threshold:
                    reasons.append(f'degenerate_bbox(diag={diag:.6f})')

        if parents:
            t = cmds.getAttr(f'{xform}.t')[0]
            r = cmds.getAttr(f'{xform}.r')[0]
            s = cmds.getAttr(f'{xform}.s')[0]
            if _is_non_finite_seq(t) or _is_non_finite_seq(r) or _is_non_finite_seq(s):
                reasons.append('nan_transform')
            elif any(abs(v) < 1e-8 for v in s):
                reasons.append('zero_scale')

        if reasons:
            bad_guides.append(
                {
                    'transform': xform,
                    'shape': shape,
                    'diag': diag,
                    'reasons': reasons,
                }
            )

    orphan_make_guides = []
    for mg in cmds.ls(type='xgmMakeGuide') or []:
        conns = cmds.listConnections(f'{mg}.outputMesh', s=False, d=True, type='xgmSplineGuide') or []
        if not conns:
            orphan_make_guides.append(mg)

    # Non-lambert scalp mesh check (Paint Tool error)
    non_lambert_scalps = []
    for mesh_shape in _get_xgen_scalp_meshes():
        sgs = cmds.listConnections(mesh_shape, type='shadingEngine') or []
        for sg in sgs:
            surf = cmds.listConnections(f'{sg}.surfaceShader', s=True, d=False) or []
            for shd in surf:
                shd_type = cmds.nodeType(shd)
                if shd_type != 'lambert':
                    non_lambert_scalps.append(
                        {'mesh': mesh_shape, 'shader': shd, 'shader_type': shd_type}
                    )

    # Selection & viewport settings
    camera_based_selection = False
    try:
        camera_based_selection = bool(cmds.selectPref(q=True, useDepth=True))
    except Exception:
        camera_based_selection = False

    default_material_panels = []
    try:
        for panel in cmds.getPanel(type='modelPanel') or []:
            try:
                if cmds.modelEditor(panel, q=True, useDefaultMaterial=True):
                    default_material_panels.append(panel)
            except Exception:
                pass
    except Exception:
        pass

    # OneDrive path check
    onedrive_paths = []
    for cand in (scene_path, workspace, os.environ.get('MAYA_APP_DIR', '')):
        if cand and 'onedrive' in cand.lower():
            onedrive_paths.append(_norm_posix(cand))

    return {
        'scene_path': _norm_posix(scene_path) if scene_path else '',
        'workspace': _norm_posix(workspace),
        'xgen_loaded': xgen_loaded,
        'imported_palettes': sorted(imported_palettes),
        'palettes': palettes_info,
        'bad_guides': bad_guides,
        'orphan_make_guides': orphan_make_guides,
        'unassociated_guides': unassociated_guides,
        'disconnected_guides': disconnected_guides,
        'non_lambert_scalps': non_lambert_scalps,
        'camera_based_selection': camera_based_selection,
        'default_material_panels': default_material_panels,
        'onedrive_paths': onedrive_paths,
        'parent_mismatches': parent_mismatches,
    }


def cleanup_scene_bad_guides(
    guide_transforms: Optional[List[str]] = None,
    delete_orphan_make_guides: bool = True,
    degenerate_threshold: float = 0.001,
) -> Dict:
    """Delete degenerate/NaN guide nodes and optional orphan xgmMakeGuide nodes in Maya."""
    from maya import cmds

    if guide_transforms is None:
        info = diagnose_maya_scene(degenerate_threshold=degenerate_threshold)
        guide_transforms = [item['transform'] for item in info['bad_guides']]

    deleted_guides: List[str] = []
    deleted_make_guides: List[str] = []

    cmds.undoInfo(openChunk=True, chunkName='XGenFixerCleanupGuides')
    try:
        candidate_mgs = set()
        for xform in guide_transforms:
            if not cmds.objExists(xform):
                continue
            shapes = cmds.listRelatives(xform, shapes=True, fullPath=True) or []
            for shp in shapes:
                for mg in cmds.listConnections(shp, type='xgmMakeGuide') or []:
                    candidate_mgs.add(mg)
            cmds.delete(xform)
            deleted_guides.append(xform)

        if delete_orphan_make_guides:
            for mg in cmds.ls(type='xgmMakeGuide') or []:
                conns = cmds.listConnections(f'{mg}.outputMesh', s=False, d=True, type='xgmSplineGuide') or []
                if not conns:
                    candidate_mgs.add(mg)
            for mg in sorted(candidate_mgs):
                if cmds.objExists(mg):
                    cmds.delete(mg)
                    deleted_make_guides.append(mg)
    finally:
        cmds.undoInfo(closeChunk=True)

    return {
        'deleted_guides': deleted_guides,
        'deleted_make_guides': deleted_make_guides,
    }


def delete_unassociated_guides(guide_shapes: Optional[List[str]] = None) -> List[str]:
    """Delete xgmSplineGuide transforms that have no connected xgmMakeGuide node."""
    from maya import cmds

    if guide_shapes is None:
        targets = []
        for shape in cmds.ls(type='xgmSplineGuide', long=True) or []:
            if not (cmds.listConnections(shape, d=False, type='xgmMakeGuide') or []):
                targets.append(shape)
    else:
        targets = list(guide_shapes)

    to_delete = []
    seen = set()
    for shape in targets:
        if not cmds.objExists(shape):
            continue
        parents = cmds.listRelatives(shape, parent=True, fullPath=True) or []
        xform = parents[0] if parents else shape
        if xform not in seen:
            seen.add(xform)
            to_delete.append(xform)

    if not to_delete:
        return []

    cmds.undoInfo(openChunk=True, chunkName='XGenFixerDeleteUnassociatedGuides')
    try:
        existing = [x for x in to_delete if cmds.objExists(x)]
        if existing:
            cmds.delete(existing)
    finally:
        cmds.undoInfo(closeChunk=True)

    return to_delete


def reattach_guides_to_scalp(guide_shapes: Optional[List[str]] = None) -> List[Tuple[str, str]]:
    """Reconnect xgmMakeGuide.outputMesh -> xgmSplineGuide.inputMesh where disconnected."""
    from maya import cmds

    if guide_shapes is None:
        guide_shapes = cmds.ls(type='xgmSplineGuide', long=True) or []

    connected: List[Tuple[str, str]] = []
    cmds.undoInfo(openChunk=True, chunkName='XGenFixerReattachGuides')
    try:
        for shape in guide_shapes:
            if not cmds.objExists(shape):
                continue
            mgs = cmds.listConnections(shape, d=False, type='xgmMakeGuide') or []
            if mgs and not (cmds.listConnections(f'{shape}.inputMesh', d=False) or []):
                cmds.connectAttr(f'{mgs[0]}.outputMesh', f'{shape}.inputMesh', force=True)
                connected.append((mgs[0], shape))
    finally:
        cmds.undoInfo(closeChunk=True)

    return connected


def _get_or_create_lambert_sg(shader_name: str = 'lambert1') -> str:
    """Return a shadingEngine driven by a real `lambert` node (Maya 2020+ initialSG uses standardSurface1)."""
    from maya import cmds

    candidates = [shader_name] if shader_name else []
    if 'lambert1' not in candidates:
        candidates.append('lambert1')
    if 'xgenPaint_lambert' not in candidates:
        candidates.append('xgenPaint_lambert')

    for shd in candidates:
        if cmds.objExists(shd) and cmds.nodeType(shd) == 'lambert':
            sgs = cmds.listConnections(f'{shd}.outColor', s=False, d=True, type='shadingEngine') or []
            for sg in sgs:
                surf = cmds.listConnections(f'{sg}.surfaceShader', s=True, d=False) or []
                if surf and cmds.nodeType(surf[0]) == 'lambert':
                    return sg

    shd = 'xgenPaint_lambert'
    if not (cmds.objExists(shd) and cmds.nodeType(shd) == 'lambert'):
        shd = cmds.shadingNode('lambert', asShader=True, name='xgenPaint_lambert')

    sg = 'xgenPaint_lambertSG'
    if not (cmds.objExists(sg) and cmds.nodeType(sg) == 'shadingEngine'):
        sg = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name='xgenPaint_lambertSG')

    surf = cmds.listConnections(f'{sg}.surfaceShader', s=True, d=False) or []
    if not surf or surf[0] != shd:
        cmds.connectAttr(f'{shd}.outColor', f'{sg}.surfaceShader', force=True)
    return sg


def assign_lambert_to_scalp(
    meshes: Optional[List[str]] = None,
    shader_name: str = 'lambert1',
) -> List[str]:
    """Assign a real Lambert shader to scalp meshes to fix XGen Paint Tool errors."""
    from maya import cmds

    if meshes is None:
        sel = cmds.ls(sl=True, dag=True, type='mesh', long=True) or []
        meshes = sel if sel else _get_xgen_scalp_meshes()

    if not meshes:
        return []

    assigned: List[str] = []
    cmds.undoInfo(openChunk=True, chunkName='XGenFixerAssignLambert')
    try:
        target_sg = _get_or_create_lambert_sg(shader_name=shader_name)
        for m in meshes:
            if cmds.objExists(m):
                cmds.sets(m, edit=True, forceElement=target_sg)
                assigned.append(m)
    finally:
        cmds.undoInfo(closeChunk=True)

    return assigned


def fix_viewport_and_selection_prefs(
    disable_camera_sel: bool = True,
    disable_default_mtl: bool = True,
) -> Dict:
    """Turn off Camera-based selection and/or Viewport Use Default Material."""
    from maya import cmds

    camera_disabled = False
    panels_updated: List[str] = []

    if disable_camera_sel:
        try:
            cmds.selectPref(useDepth=False)
            camera_disabled = True
        except Exception:
            pass

    if disable_default_mtl:
        try:
            for panel in cmds.getPanel(type='modelPanel') or []:
                try:
                    if cmds.modelEditor(panel, q=True, useDefaultMaterial=True):
                        cmds.modelEditor(panel, edit=True, useDefaultMaterial=False)
                        panels_updated.append(panel)
                except Exception:
                    pass
        except Exception:
            pass

    return {
        'camera_based_selection_disabled': camera_disabled,
        'panels_updated': panels_updated,
    }


def fix_guide_popping(
    guides: Optional[List[str]] = None,
    u_loc: float = 0.5,
    v_loc: float = 0.5,
) -> List[Dict]:
    """Set ul and vl (default 0.5) on the given or currently selected XGen guides."""
    from maya import cmds

    shapes: List[str] = []
    if guides is None:
        shapes = cmds.ls(sl=True, dag=True, type='xgmSplineGuide', long=True) or []
    else:
        for g in guides:
            if not cmds.objExists(g):
                continue
            if cmds.nodeType(g) == 'xgmSplineGuide':
                shapes.append((cmds.ls(g, long=True) or [g])[0])
            else:
                shapes.extend(cmds.listRelatives(g, ad=True, type='xgmSplineGuide', fullPath=True) or [])

    updated: List[Dict] = []
    seen = set()
    cmds.undoInfo(openChunk=True, chunkName='XGenFixerFixGuidePopping')
    try:
        for shp in shapes:
            if shp in seen or not cmds.objExists(shp):
                continue
            seen.add(shp)
            if not (cmds.attributeQuery('ul', node=shp, exists=True) and cmds.attributeQuery('vl', node=shp, exists=True)):
                continue
            old_ul = float(cmds.getAttr(f'{shp}.ul'))
            old_vl = float(cmds.getAttr(f'{shp}.vl'))
            fid = int(cmds.getAttr(f'{shp}.fid')) if cmds.attributeQuery('fid', node=shp, exists=True) else -1
            for attr_name, target_val in (('ul', u_loc), ('vl', v_loc)):
                plug = f'{shp}.{attr_name}'
                was_locked = bool(cmds.getAttr(plug, lock=True))
                if was_locked:
                    cmds.setAttr(plug, lock=False)
                cmds.setAttr(plug, target_val)
                if was_locked:
                    cmds.setAttr(plug, lock=True)
            updated.append(
                {
                    'guide': shp,
                    'fid': fid,
                    'old_ul': old_ul,
                    'old_vl': old_vl,
                    'new_ul': u_loc,
                    'new_vl': v_loc,
                }
            )
    finally:
        cmds.undoInfo(closeChunk=True)

    return updated


def _scale_width_expression(expr: str, factor: float) -> str:
    stripped = expr.strip()
    m = WIDTH_EXPR_RE.match(stripped)
    if m:
        new_val = float(m.group(2)) * factor
        return f'{m.group(1)}{new_val:.6g}{m.group(3)}'
    try:
        val = float(stripped)
        return f'{val * factor:.6g}'
    except ValueError:
        return f'({stripped}) * {factor:.6g}'


def scale_xgen_descriptions(
    scale_factor: float,
    palette: Optional[str] = None,
    descriptions: Optional[List[str]] = None,
) -> Dict:
    """Scale guide transforms and SplinePrimitive width by scale_factor. Note: Stray cannot be scaled."""
    if scale_factor <= 0:
        raise ValueError('scale_factor must be greater than 0.')

    from maya import cmds
    import xgenm as xg

    palettes = [palette] if palette else list(xg.palettes() or [])
    scaled_guides_count = 0
    updated_widths: List[Tuple[str, str, str, str]] = []

    cmds.undoInfo(openChunk=True, chunkName='XGenFixerScaleDescriptions')
    try:
        for pal in palettes:
            descs = descriptions if descriptions is not None else list(xg.descriptions(pal) or [])
            for desc in descs:
                if cmds.objExists(desc):
                    guide_shapes = cmds.listRelatives(desc, ad=True, type='xgmSplineGuide', fullPath=True) or []
                    seen_xforms = set()
                    for shp in guide_shapes:
                        parents = cmds.listRelatives(shp, parent=True, fullPath=True) or []
                        if not parents:
                            continue
                        xform = parents[0]
                        if xform in seen_xforms:
                            continue
                        seen_xforms.add(xform)
                        sx, sy, sz = cmds.getAttr(f'{xform}.s')[0]
                        cmds.setAttr(
                            f'{xform}.s',
                            sx * scale_factor,
                            sy * scale_factor,
                            sz * scale_factor,
                            type='double3',
                        )
                        scaled_guides_count += 1

                try:
                    old_width = xg.getAttr('width', pal, desc, 'SplinePrimitive')
                    new_width = _scale_width_expression(old_width, scale_factor)
                    xg.setAttr('width', new_width, pal, desc, 'SplinePrimitive')
                    updated_widths.append((pal, desc, old_width, new_width))
                except Exception:
                    pass
    finally:
        cmds.undoInfo(closeChunk=True)

    return {
        'scale_factor': scale_factor,
        'scaled_guides_count': scaled_guides_count,
        'updated_widths': updated_widths,
        'note': 'Stray cannot be scaled in XGen.',
    }


def reopen_and_sync_scene(
    scene_path: str,
    project_dir: Optional[str] = None,
    cleanup_degenerate: bool = True,
    save_after: bool = False,
) -> Dict:
    """Load xgenToolkit, optionally set workspace, reopen scene, clean degenerate guides, and report."""
    from maya import cmds

    if not cmds.pluginInfo('xgenToolkit', q=True, loaded=True):
        cmds.loadPlugin('xgenToolkit', quiet=False)

    if project_dir and os.path.isdir(project_dir):
        cmds.workspace(_norm_posix(os.path.abspath(project_dir)), openWorkspace=True)

    cmds.file(_norm_posix(os.path.abspath(scene_path)), open=True, force=True)
    cleanup_res = {'deleted_guides': [], 'deleted_make_guides': []}
    if cleanup_degenerate:
        diag = diagnose_maya_scene()
        if diag['bad_guides']:
            cleanup_res = cleanup_scene_bad_guides(
                [item['transform'] for item in diag['bad_guides']]
            )

    if save_after:
        cmds.file(save=True, force=True)

    final_diag = diagnose_maya_scene()
    final_diag['cleanup'] = cleanup_res
    return final_diag


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def _print_report(report: XGenFileReport) -> None:
    print(f'File: {report.file_path} (exists={report.exists})')
    if not report.exists:
        for iss in report.issues:
            print(f'  [{iss.severity}] {iss.code}: {iss.message}')
        return
    print(f'  Palette: {report.palette_name} (parent={report.palette_parent!r}) | Descriptions: {report.descriptions}')
    print(f'  Guides: {report.total_guides_by_desc} | BOM={report.has_bom} | EOL={report.line_ending}')
    print(f'  Detected project={report.detected_project_dir} | data={report.detected_data_path}')
    if not report.issues:
        print('  Status: OK (no issues)')
    else:
        for iss in report.issues:
            loc = f'L{iss.line_no} ' if iss.line_no else ''
            print(f'  [{iss.severity}] {loc}{iss.code}: {iss.message}')


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description='Diagnose and repair corrupted XGen (.xgen) files.')
    sub = parser.add_subparsers(dest='command', required=True)

    p_diag = sub.add_parser('diagnose', help='Diagnose .xgen file(s) or scene.')
    p_diag.add_argument('target', help='Path to .xgen, .mb/.ma scene, or directory.')
    p_diag.add_argument('--project-dir', default=None, help='Optional Maya project directory.')

    p_rep = sub.add_parser('repair', help='Repair .xgen file(s).')
    p_rep.add_argument('target', help='Path to .xgen, .mb/.ma scene, or directory.')
    p_rep.add_argument('--nan-action', choices=('remove', 'zero'), default='remove')
    p_rep.add_argument('--path-mode', choices=('absolute', 'project_var', 'both'), default='project_var')
    p_rep.add_argument('--project-dir', default=None)
    p_rep.add_argument('--no-counts', action='store_true')
    p_rep.add_argument('--no-bom', action='store_true')
    p_rep.add_argument('--no-paths', action='store_true')
    p_rep.add_argument('--no-renderer', action='store_true')
    p_rep.add_argument('--no-backslash', action='store_true')
    p_rep.add_argument('--no-backup', action='store_true')
    p_rep.add_argument('--dry-run', action='store_true')

    args = parser.parse_args(argv)
    files, missing = find_related_xgen_files(args.target)
    for m in missing:
        print(f'[WARNING] Scene references missing .xgen file: {m}')

    if not files:
        print('No .xgen files found for target:', args.target)
        return 1

    exit_code = 0
    for fpath in files:
        if args.command == 'diagnose':
            rep = diagnose_xgen_file(fpath, project_dir=args.project_dir)
            _print_report(rep)
            if rep.has_errors:
                exit_code = 2
        elif args.command == 'repair':
            res = repair_xgen_file(
                fpath,
                nan_action=args.nan_action,
                fix_counts=not args.no_counts,
                fix_bom=not args.no_bom,
                fix_paths=not args.no_paths,
                path_mode=args.path_mode,
                project_dir=args.project_dir,
                create_backup=not args.no_backup,
                dry_run=args.dry_run,
                fix_renderer=not args.no_renderer,
                fix_backslashes=not args.no_backslash,
            )
            for msg in res.messages:
                print(msg)
            if res.post_report:
                _print_report(res.post_report)
                if res.post_report.has_errors:
                    exit_code = 2
    return exit_code


if __name__ == '__main__':
    sys.exit(main())
