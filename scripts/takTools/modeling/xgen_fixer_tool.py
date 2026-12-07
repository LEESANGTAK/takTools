"""Qt UI tool for diagnosing, repairing, and troubleshooting XGen files and Maya scenes."""

import os
import webbrowser

from maya import cmds

try:
    from ..shelf_dock import qt_compat
    QtCore = qt_compat.QtCore
    QtGui = qt_compat.QtGui
    QtWidgets = qt_compat.QtWidgets
    QAction = qt_compat.QAction
    QActionGroup = getattr(QtGui, 'QActionGroup', None) or getattr(QtWidgets, 'QActionGroup')
    _get_maya_main_window = qt_compat.get_maya_main_window
except Exception:
    from maya import OpenMayaUI as omui

    try:
        MAYA_VERSION = int(str(cmds.about(version=True)).split('.')[0])
    except Exception:
        MAYA_VERSION = 2024

    if MAYA_VERSION >= 2025:
        from PySide6 import QtCore, QtGui, QtWidgets
        from shiboken6 import wrapInstance
        QAction = QtGui.QAction
        QActionGroup = QtGui.QActionGroup
    else:
        from PySide2 import QtCore, QtGui, QtWidgets
        from shiboken2 import wrapInstance
        QAction = QtWidgets.QAction
        QActionGroup = QtWidgets.QActionGroup

    def _get_maya_main_window():
        ptr = omui.MQtUtil.mainWindow()
        return wrapInstance(int(ptr), QtWidgets.QWidget) if ptr else None

from ..utils import xgen_fixer


WINDOW_OBJECT_NAME = 'takXGenFixerWin'
WINDOW_TITLE = 'XGen Fixer'
LANGUAGE_OPTION_VAR = 'takXGenFixerLanguage'
HELP_HTML_PATH = os.path.normpath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..', 'docs', 'xgen_fixer_help.html')
)

_SEVERITY_COLORS = {
    'ERROR': '#d9534f',
    'WARNING': '#f0ad4e',
    'INFO': '#5bc0de',
    'OK': '#5cb85c',
}

_NAN_VALUES = ('remove', 'zero')
_PATH_MODE_VALUES = ('project_var', 'both', 'absolute')
_RENAME_TYPE_VALUES = ('scalp', 'collection', 'description')
_PRESET_KEYS = ('Mask', 'Amount', 'Noise Frequency', 'Noise Magnitude')

_TR = {
    'en': {
        'win_title': 'XGen Fixer',
        # Menus
        'menu_lang': 'Language',
        'lang_en': 'English',
        'lang_ko': '한국어 (Korean)',
        'menu_help': 'Help',
        'help_guide': 'User Guide (HTML)',
        'help_guide_tt': 'Open the bilingual XGen Fixer & Troubleshooting HTML manual in your browser.',
        'help_about': 'About XGen Fixer',
        # Tabs
        'tab_file': '1. File Fixer',
        'tab_file_tt': 'Diagnose and repair .xgen files (NaN guides, count mismatch, SculptRenderer, backslash, paths).',
        'tab_scene': '2. Scene Troubleshooter',
        'tab_scene_tt': 'Diagnose and fix issues inside the currently open Maya scene (guides, popping, Paint Tool, viewport).',
        'tab_util': '3. Utilities',
        'tab_util_tt': 'Safe Rename for XGen assets, Description Scaling, and SeExpr Expression Presets.',
        # Tab 1: Target
        'grp_target': '1. Target Selection (Drag & Drop .mb / .ma / .xgen / Folder)',
        'lbl_target': 'Target (.mb/.ma/.xgen):',
        'target_ph': 'Select a Maya scene (.mb/.ma), .xgen file, or folder...',
        'target_tt': 'Path to a Maya scene (.mb/.ma), .xgen file, or folder. Drag & drop is supported.',
        'btn_cur_scene': 'Current Scene',
        'btn_cur_scene_tt': 'Load the currently open Maya scene path into Target.',
        'btn_browse_target': 'Browse...',
        'btn_browse_target_tt': 'Browse for a .mb, .ma, or .xgen file on disk.',
        'lbl_proj': 'Project Dir (Optional):',
        'proj_ph': 'Auto-detect from file location',
        'proj_tt': 'Optional Maya project root containing xgen/collections/. Leave empty to auto-detect.',
        'btn_browse_proj': 'Browse...',
        'btn_browse_proj_tt': 'Select a Maya project root folder manually.',
        'btn_clear_proj': 'Clear',
        'btn_clear_proj_tt': 'Clear Project Dir to resume automatic detection.',
        # Tab 1: Diagnostics
        'grp_diag': '2. Diagnostics',
        'btn_diagnose': 'Diagnose File && Open Scene',
        'btn_diagnose_tt': 'Scan target .xgen file(s) and inspect the currently open Maya scene.',
        'status_ready': 'Ready. Click Diagnose to inspect target and open scene.',
        'status_err': 'Errors: {err}, Warnings: {warn} - Repair recommended.',
        'status_warn': 'Warnings: {warn} (0 Errors) - Check path/guide warnings.',
        'status_ok': 'OK - No XGen file or scene issues detected.',
        'tree_headers': ('Severity', 'Target', 'Issue', 'Details'),
        'tree_tt': 'Diagnostic findings from .xgen files and the currently open Maya scene.',
        # Tab 1: Repair Options
        'grp_opts': '3. Repair Options',
        'lbl_nan': 'Invalid / NaN Guide Action:',
        'nan_items': ('Remove Corrupted Guide (Recommended)', 'Replace NaN/Inf with 0.0'),
        'nan_tt': 'How to handle guides with -nan(ind)/inf values or broken CV counts.',
        'chk_counts_bom': 'Fix guide count mismatch && UTF-8 BOM',
        'chk_counts_bom_tt': 'Recalculate Patches/Guides header counts, remove UTF-8 BOM, and normalize to LF.',
        'chk_renderer': 'Fix invalid Renderer (e.g. SculptRenderer -> RendermanRenderer)',
        'chk_renderer_tt': 'Remove unsupported *Renderer blocks and replace Active *Renderer with RendermanRenderer.',
        'chk_backslash': 'Fix Backslash (\\ -> /) in paths',
        'chk_backslash_tt': 'Convert Windows backslashes (\\) to forward slashes (/) in file paths and map() calls.',
        'chk_paths': 'Fix broken xgProjectPath / xgDataPath',
        'chk_paths_tt': 'Update non-existent xgProjectPath / xgDataPath entries to match your local folder.',
        'lbl_path_mode': 'Path Mode:',
        'path_mode_items': ('${PROJECT} Variable (Recommended)', 'Both (${PROJECT};Absolute)', 'Absolute Path (No Set Project)'),
        'path_mode_tt': 'How xgDataPath is written: ${PROJECT} is the standard XGen Set Project workflow (default); Both adds local fallback.',
        'chk_backup': 'Create backup before repair (_xgen_fixer_backup/)',
        'chk_backup_tt': 'Save a timestamped backup copy in _xgen_fixer_backup/ before modifying .xgen files.',
        # Tab 1: Actions
        'btn_repair': 'Repair .xgen File(s)',
        'btn_repair_tt': 'Repair the target .xgen file(s) on disk without reopening the Maya scene.',
        'btn_repair_reopen': 'Repair && Reopen Scene',
        'btn_repair_reopen_tt': 'Repair .xgen file(s), reopen the Maya scene so XGen imports cleanly, and remove degenerate guides.',
        # Tab 2: Scene Troubleshooter
        'btn_diag_scene': 'Diagnose Current Scene',
        'btn_diag_scene_tt': 'Inspect the open Maya scene for XGen palette, guide, shader, viewport, and OneDrive issues.',
        'scene_status_ready': 'Click "Diagnose Current Scene" to inspect the open Maya scene.',
        'scene_status_err': 'Scene Errors: {err}, Warnings: {warn}',
        'scene_status_warn': 'Scene Warnings: {warn} (0 Errors)',
        'scene_status_ok': 'Current scene XGen status is OK.',
        'grp_guide_fix': 'Guide Issues',
        'btn_del_unassoc': 'Delete Unassociated Guides',
        'btn_del_unassoc_tt': "Fixes 'Candidate guides have not been associated!' by deleting guides without an xgmMakeGuide node.",
        'btn_reattach': 'Re-attach Guides to Scalp',
        'btn_reattach_tt': "Fixes 'Guide has geometry but no vertices. Missing MakeGuide?' by reconnecting xgmMakeGuide.outputMesh -> inputMesh.",
        'btn_sel_degen': 'Select Degenerate Guides',
        'btn_sel_degen_tt': 'Select guides in the open scene whose bounding box is ~0 or contains NaN/Zero-scale.',
        'btn_del_degen': 'Delete Degenerate Guides',
        'btn_del_degen_tt': 'Delete degenerate/NaN guides and orphan xgmMakeGuide nodes (undoable).',
        'grp_popping': 'Guide Popping Fix (Reset ULoc / VLoc)',
        'lbl_uloc': 'U Loc:',
        'uloc_tt': 'Target U location inside the bound face (0.5 places the guide center-face to prevent popping).',
        'lbl_vloc': 'V Loc:',
        'vloc_tt': 'Target V location inside the bound face (0.5 places the guide center-face to prevent popping).',
        'btn_fix_popping': 'Fix Guide Popping (Selected)',
        'btn_fix_popping_tt': 'Set ULoc / VLoc (default 0.5) on the currently selected XGen guide(s) to reduce animation popping.',
        'grp_paint_vp': 'Paint Tool, Viewport && Palette Parent',
        'btn_lambert': 'Assign Lambert to Scalp',
        'btn_lambert_tt': "Fixes 'Runtime error while setting up paint tool' by assigning lambert1 to selected/scalp meshes.",
        'btn_cam_sel': 'Disable Camera-Based Selection',
        'btn_cam_sel_tt': 'Turn off Preferences > Selection > Camera-based selection so XGen guides can be selected.',
        'btn_def_mtl': 'Disable Use Default Material',
        'btn_def_mtl_tt': 'Turn off Viewport > Shading > Use default material so XGen primitives become visible.',
        'btn_sync_parent': 'Sync Palette Parent in .xgen',
        'btn_sync_parent_tt': 'Update Palette parent attribute inside .xgen to match the Maya xgmPalette parent transform.',
        # Tab 3: Utilities
        'grp_rename': 'Safe Rename (.xgen + xgen/collections files)',
        'lbl_rename_type': 'Target Type:',
        'rename_items': ('Scalp Mesh', 'Collection', 'Description'),
        'rename_type_tt': 'Choose whether to rename a Scalp Mesh, Collection (Palette), or Description.',
        'lbl_old_name': 'Old Name:',
        'old_name_ph': 'Current name (e.g. skin or basehair)',
        'old_name_tt': 'Exact existing name used in the .xgen file and xgen/collections/ folder.',
        'lbl_new_name': 'New Name:',
        'new_name_ph': 'New name',
        'new_name_tt': 'New name to apply across .xgen, .ptx/.xuv files, and folders.',
        'btn_apply_rename': 'Apply Safe Rename',
        'btn_apply_rename_tt': 'Backup .xgen, update references inside .xgen, and rename matching .ptx/.xuv/folders.',
        'grp_scale': 'XGen Scaling (Guides && Width)',
        'lbl_scale_col': 'Collection:',
        'scale_col_tt': 'Loaded XGen collection in the open scene (or All).',
        'btn_refresh_col': 'Refresh',
        'btn_refresh_col_tt': 'Reload loaded XGen collections from the current scene.',
        'lbl_scale_factor': 'Scale Factor:',
        'scale_factor_tt': 'Multiplier applied to guide scale and SplinePrimitive width (e.g. 0.1 or 10.0).',
        'btn_apply_scale': 'Scale Guides && Width',
        'btn_apply_scale_tt': 'Multiply each Description guide scale and width by Scale Factor.',
        'lbl_stray_note': 'Note: Stray percentage/expressions cannot be scaled automatically in XGen.',
        'grp_expr': 'Expression Presets (XGen Manual)',
        'lbl_preset': 'Preset:',
        'preset_tt': 'Select a common XGen SeExpr preset from your XGen Manual.',
        'preset_preview_tt': 'Read-only preview of the selected SeExpr expression.',
        'btn_copy_expr': 'Copy to Clipboard',
        'btn_copy_expr_tt': 'Copy this SeExpr expression to the system clipboard.',
        # Log
        'grp_log': 'Log',
        'log_tt': 'Detailed operation logs, backup locations, and diagnostic results.',
        # Dialogs
        'msg_select_target': 'Please select a target .mb/.ma/.xgen file or folder.',
        'msg_no_xgen': 'No .xgen files found for:\n{target}',
        'msg_need_scene': 'Please specify a Maya scene file (.mb / .ma) to reopen.',
        'msg_unsaved': 'Current Maya scene has unsaved changes.\nSave current scene before repairing & reopening?',
        'msg_need_names': 'Please enter both Old Name and New Name.',
        'msg_rename_done': 'Safe Rename completed.\nReplaced lines: {lines}',
        'msg_about': (
            'XGen Fixer\n\n'
            'Diagnoses and repairs corrupted .xgen files (NaN guides, count mismatch, '
            'SculptRenderer, backslashes, paths) and Maya XGen scene issues.\n\n'
            'See Help > User Guide (HTML) for full documentation.'
        ),
    },
    'ko': {
        'win_title': 'XGen Fixer (XGen 진단 및 복구)',
        # Menus
        'menu_lang': '언어 (Language)',
        'lang_en': 'English',
        'lang_ko': '한국어 (Korean)',
        'menu_help': '도움말 (Help)',
        'help_guide': '사용자 가이드 열기 (HTML)',
        'help_guide_tt': '한글/영문 XGen Fixer 및 트러블슈팅 도움말 HTML을 브라우저에서 엽니다.',
        'help_about': 'XGen Fixer 정보',
        # Tabs
        'tab_file': '1. 파일 복구',
        'tab_file_tt': '.xgen 파일 진단 및 복구 (NaN 가이드, 개수 불일치, SculptRenderer, 역슬래시, 경로 보정)',
        'tab_scene': '2. 씬 트러블슈팅',
        'tab_scene_tt': '현재 열려 있는 Maya 씬 내부 문제 진단 및 해결 (가이드 연결, Popping, Paint Tool, 뷰포트 등)',
        'tab_util': '3. 유틸리티',
        'tab_util_tt': 'XGen 안전 이름 변경(Safe Rename), 스케일 보정, 자주 쓰는 Expression 프리셋 제공',
        # Tab 1: Target
        'grp_target': '1. 대상 선택 (.mb / .ma / .xgen / 폴더 드래그 앤 드롭 가능)',
        'lbl_target': '대상 (.mb/.ma/.xgen):',
        'target_ph': 'Maya 씬(.mb/.ma), .xgen 파일 또는 폴더를 선택하세요...',
        'target_tt': '진단·복구할 Maya 씬(.mb/.ma), .xgen 파일 또는 폴더 경로입니다. 드래그 앤 드롭도 지원합니다.',
        'btn_cur_scene': '현재 씬 불러오기',
        'btn_cur_scene_tt': '현재 Maya에 열려 있는 씬 파일 경로를 대상에 입력합니다.',
        'btn_browse_target': '찾아보기...',
        'btn_browse_target_tt': '디스크에서 .mb, .ma, .xgen 파일을 선택합니다.',
        'lbl_proj': '프로젝트 폴더 (선택):',
        'proj_ph': '파일 위치에서 자동 감지',
        'proj_tt': 'xgen/collections/가 들어있는 Maya 프로젝트 루트 폴더입니다. 비워두면 자동 감지합니다.',
        'btn_browse_proj': '찾아보기...',
        'btn_browse_proj_tt': 'Maya 프로젝트 루트 폴더를 수동으로 지정합니다.',
        'btn_clear_proj': '지우기',
        'btn_clear_proj_tt': '지정한 프로젝트 폴더를 비우고 자동 감지로 되돌립니다.',
        # Tab 1: Diagnostics
        'grp_diag': '2. 진단 결과',
        'btn_diagnose': '파일 && 열린 씬 진단',
        'btn_diagnose_tt': '대상 .xgen 파일과 현재 열려 있는 Maya 씬의 XGen 상태를 함께 점검합니다.',
        'status_ready': '준비됨. 진단 버튼을 눌러 파일과 열린 씬을 점검하세요.',
        'status_err': '오류: {err}건, 경고: {warn}건 - 복구를 권장합니다.',
        'status_warn': '경고: {warn}건 (오류 0건) - 경로 또는 경고 항목을 확인하세요.',
        'status_ok': '정상 - 감지된 .xgen 파일 및 씬 오류가 없습니다.',
        'tree_headers': ('심각도', '대상', '항목', '상세 내용'),
        'tree_tt': '.xgen 파일 및 현재 열린 Maya 씬에서 발견된 진단 항목 목록입니다.',
        # Tab 1: Repair Options
        'grp_opts': '3. 복구 옵션',
        'lbl_nan': '손상/NaN 가이드 처리:',
        'nan_items': ('손상된 가이드 블록 제거 (권장)', 'NaN/Inf 값만 0.0으로 치환'),
        'nan_tt': '-nan(ind)/inf 좌표가 포함되었거나 CV 줄 수가 손상된 가이드를 처리하는 방식입니다.',
        'chk_counts_bom': '가이드 개수 불일치 && UTF-8 BOM 수정',
        'chk_counts_bom_tt': 'Patches/Guides 선언 개수를 실제 개수와 맞추고 UTF-8 BOM 제거 및 LF 줄바꿈으로 정리합니다.',
        'chk_renderer': '잘못된 Renderer 수정 (예: SculptRenderer → RendermanRenderer)',
        'chk_renderer_tt': "ValueError를 유발하는 비표준 Renderer 블록을 제거하고 Active 설정을 RendermanRenderer로 복구합니다.",
        'chk_backslash': '경로 내 역슬래시(\\ → /) 수정',
        'chk_backslash_tt': '파일 경로 및 map() 함수 안의 Windows 역슬래시(\\)를 슬래시(/)로 변환합니다.',
        'chk_paths': '깨진 xgProjectPath / xgDataPath 복구',
        'chk_paths_tt': '존재하지 않는 이전 PC의 프로젝트/데이터 경로를 현재 로컬 폴더 경로로 교정합니다.',
        'lbl_path_mode': '경로 기록 방식:',
        'path_mode_items': ('${PROJECT} 변수 사용 (권장)', '둘 다 (${PROJECT};절대경로)', '절대 경로 (Set Project 없이 열림)'),
        'path_mode_tt': 'xgDataPath 저장 형식: 기본값(${PROJECT})은 표준 Set Project 작업 방식이며, 둘 다는 로컬 백업 경로를 함께 기록합니다.',
        'chk_backup': '복구 전 자동 백업 생성 (_xgen_fixer_backup/)',
        'chk_backup_tt': '.xgen 파일을 수정하기 전에 타임스탬프 백업 폴더(_xgen_fixer_backup/)에 원본을 복사합니다.',
        # Tab 1: Actions
        'btn_repair': '.xgen 파일만 복구',
        'btn_repair_tt': 'Maya 씬을 다시 열지 않고 디스크의 .xgen 파일만 안전하게 복구합니다.',
        'btn_repair_reopen': '복구 후 씬 다시 열기',
        'btn_repair_reopen_tt': '.xgen 파일을 복구한 뒤 Maya에서 씬을 다시 열어 XGen을 재임포트하고 퇴화 가이드까지 정리합니다.',
        # Tab 2: Scene Troubleshooter
        'btn_diag_scene': '현재 열린 씬 진단',
        'btn_diag_scene_tt': '열려 있는 Maya 씬의 팔레트 임포트, 가이드 연결, 셰이더, 뷰포트 설정, OneDrive 경로를 진단합니다.',
        'scene_status_ready': '"현재 열린 씬 진단" 버튼을 눌러 씬 내부 XGen 문제를 점검하세요.',
        'scene_status_err': '씬 오류: {err}건, 경고: {warn}건',
        'scene_status_warn': '씬 경고: {warn}건 (오류 0건)',
        'scene_status_ok': '현재 열린 씬의 XGen 상태가 정상입니다.',
        'grp_guide_fix': '가이드 문제 해결',
        'btn_del_unassoc': '연결 안 된 가이드 삭제',
        'btn_del_unassoc_tt': "'Candidate guides have not been associated!' 오류의 원인인 xgmMakeGuide 미연결 가이드를 삭제합니다.",
        'btn_reattach': '가이드-Scalp 재연결',
        'btn_reattach_tt': "'Guide has geometry but no vertices. Missing MakeGuide?' 오류를 xgmMakeGuide.outputMesh → inputMesh 연결로 복구합니다.",
        'btn_sel_degen': '퇴화 가이드 선택',
        'btn_sel_degen_tt': '바운딩 박스가 ~0이거나 NaN/Zero-scale인 불량 가이드를 뷰포트에서 선택합니다.',
        'btn_del_degen': '퇴화 가이드 삭제',
        'btn_del_degen_tt': '퇴화/NaN 가이드와 고아 xgmMakeGuide 노드를 삭제합니다 (Undo 가능).',
        'grp_popping': '가이드 튐(Popping) 수정 (ULoc / VLoc 리셋)',
        'lbl_uloc': 'U Loc:',
        'uloc_tt': '바인딩된 페이스 내 U 좌표입니다. 0.5로 설정하면 경계 튀는 현상을 줄입니다.',
        'lbl_vloc': 'V Loc:',
        'vloc_tt': '바인딩된 페이스 내 V 좌표입니다. 0.5로 설정하면 경계 튀는 현상을 줄입니다.',
        'btn_fix_popping': '가이드 Popping 수정 (선택된 가이드)',
        'btn_fix_popping_tt': '현재 뷰포트에서 선택한 XGen 가이드의 ULoc / VLoc 값을 지정 값(기본 0.5)으로 설정합니다.',
        'grp_paint_vp': 'Paint Tool, 뷰포트 && Palette 부모 동기화',
        'btn_lambert': 'Scalp에 Lambert 할당',
        'btn_lambert_tt': "'Runtime error while setting up paint tool' 해결을 위해 선택 메쉬(또는 Scalp 전체)에 lambert1을 할당합니다.",
        'btn_cam_sel': 'Camera-based Selection 끄기',
        'btn_cam_sel_tt': 'Preferences > Selection > Camera-based selection을 꺼서 XGen 가이드 선택이 안 되는 문제를 해결합니다.',
        'btn_def_mtl': 'Use Default Material 끄기',
        'btn_def_mtl_tt': 'Viewport > Shading > Use default material을 꺼서 XGen 프리미티브가 안 보이는 문제를 해결합니다.',
        'btn_sync_parent': '.xgen의 Palette parent 동기화',
        'btn_sync_parent_tt': '씬의 xgmPalette 부모 Transform 이름과 일치하도록 .xgen 파일의 parent 속성을 수정합니다.',
        # Tab 3: Utilities
        'grp_rename': '안전한 이름 변경 (.xgen + xgen/collections 파일 일괄 변경)',
        'lbl_rename_type': '변경 대상:',
        'rename_items': ('Scalp 메쉬 (Scalp Mesh)', '컬렉션 (Collection)', '디스크립션 (Description)'),
        'rename_type_tt': '이름을 변경할 XGen 요소 종류(Scalp 메쉬 / 컬렉션 / 디스크립션)를 선택합니다.',
        'lbl_old_name': '기존 이름:',
        'old_name_ph': '현재 이름 (예: skin 또는 basehair)',
        'old_name_tt': '.xgen 파일 및 xgen/collections/ 폴더에 기록된 기존 이름입니다.',
        'lbl_new_name': '새 이름:',
        'new_name_ph': '변경할 새 이름',
        'new_name_tt': '.xgen 파일, .ptx/.xuv 파일 및 폴더에 적용할 새 이름입니다.',
        'btn_apply_rename': '안전 이름 변경 실행',
        'btn_apply_rename_tt': '.xgen 백업 후 내부 참조를 치환하고 관련 .ptx/.xuv 파일 및 폴더 이름을 함께 변경합니다.',
        'grp_scale': 'XGen 스케일 보정 (가이드 && Width)',
        'lbl_scale_col': '컬렉션:',
        'scale_col_tt': '현재 씬에 로드된 XGen 컬렉션을 선택합니다.',
        'btn_refresh_col': '새로고침',
        'btn_refresh_col_tt': '현재 씬에서 로드된 XGen 컬렉션 목록을 다시 불러옵니다.',
        'lbl_scale_factor': '스케일 배율:',
        'scale_factor_tt': '가이드 스케일과 SplinePrimitive width에 곱할 배율입니다 (예: 0.1 또는 10.0).',
        'btn_apply_scale': '가이드 && Width 스케일 적용',
        'btn_apply_scale_tt': '선택한 컬렉션의 모든 Description 가이드 스케일과 width에 배율을 곱합니다.',
        'lbl_stray_note': '주의: XGen에서 Stray(잔머리 비율/수식)는 자동으로 스케일링되지 않습니다.',
        'grp_expr': '자주 쓰는 Expression 프리셋 (XGen Manual)',
        'lbl_preset': '프리셋:',
        'preset_tt': '노트에 정리된 XGen SeExpr 프리셋을 선택합니다.',
        'preset_preview_tt': '선택한 SeExpr 수식 코드 미리보기입니다.',
        'btn_copy_expr': '클립보드에 복사',
        'btn_copy_expr_tt': '이 SeExpr 수식을 클립보드에 복사하여 XGen 표현식 창에 바로 붙여넣을 수 있습니다.',
        # Log
        'grp_log': '로그',
        'log_tt': '작업 내역, 백업 파일 경로 및 상세 진단 로그가 출력됩니다.',
        # Dialogs
        'msg_select_target': '대상 .mb/.ma/.xgen 파일 또는 폴더를 먼저 선택해 주세요.',
        'msg_no_xgen': '지정한 대상에서 .xgen 파일을 찾을 수 없습니다:\n{target}',
        'msg_need_scene': '다시 열 Maya 씬 파일(.mb / .ma)을 지정해 주세요.',
        'msg_unsaved': '현재 열린 Maya 씬에 저장하지 않은 변경 사항이 있습니다.\n복구 및 재오픈 전에 현재 씬을 저장하시겠습니까?',
        'msg_need_names': '기존 이름과 새 이름을 모두 입력해 주세요.',
        'msg_rename_done': '안전 이름 변경이 완료되었습니다.\n변경된 줄 수: {lines}',
        'msg_about': (
            'XGen Fixer\n\n'
            '손상된 .xgen 파일(NaN 가이드, 개수 불일치, SculptRenderer, 역슬래시, 경로 깨짐)과\n'
            'Maya 씬 내부 XGen 오류를 진단하고 복구하는 도구입니다.\n\n'
            '자세한 내용은 상단 메뉴 [도움말 > 사용자 가이드 열기 (HTML)]를 참고하세요.'
        ),
    },
}


def get_saved_language():
    """Return persisted UI language ('ko' or 'en'), defaulting to 'ko'."""
    try:
        if cmds.optionVar(exists=LANGUAGE_OPTION_VAR):
            lang = cmds.optionVar(q=LANGUAGE_OPTION_VAR)
            if lang in _TR:
                return lang
    except Exception:
        pass
    return 'ko'


def save_language(lang):
    """Persist UI language in Maya optionVar."""
    if lang in _TR:
        try:
            cmds.optionVar(sv=(LANGUAGE_OPTION_VAR, lang))
        except Exception:
            pass


class XGenFixerDialog(QtWidgets.QDialog):
    """Maya dialog for XGen file repair, scene troubleshooting, and utilities."""

    def __init__(self, parent=None):
        super(XGenFixerDialog, self).__init__(parent)
        self.setObjectName(WINDOW_OBJECT_NAME)
        self.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowContextHelpButtonHint)
        self.resize(820, 780)
        self.setAcceptDrops(True)

        self._lang = get_saved_language()
        self._last_scene_diag = None
        self._last_scene_bad_guides = []
        self._last_parent_mismatches = []

        self._build_ui()
        self._connect_signals()
        self._retranslate_ui()
        self._load_current_scene_target(quiet=True)
        self._refresh_collections()
        self._on_preset_changed()

    # ------------------------------------------------------------------
    # UI setup
    # ------------------------------------------------------------------
    def _build_ui(self):
        root_layout = QtWidgets.QVBoxLayout(self)
        root_layout.setContentsMargins(8, 6, 8, 8)
        root_layout.setSpacing(6)

        # Menu Bar
        self.menu_bar = QtWidgets.QMenuBar(self)
        root_layout.setMenuBar(self.menu_bar)

        self.menu_lang = self.menu_bar.addMenu('')
        self.lang_group = QActionGroup(self)
        self.lang_group.setExclusive(True)
        self.act_lang_ko = QAction('', self, checkable=True)
        self.act_lang_en = QAction('', self, checkable=True)
        self.lang_group.addAction(self.act_lang_ko)
        self.lang_group.addAction(self.act_lang_en)
        self.menu_lang.addAction(self.act_lang_ko)
        self.menu_lang.addAction(self.act_lang_en)
        self.act_lang_ko.setChecked(self._lang == 'ko')
        self.act_lang_en.setChecked(self._lang == 'en')

        self.menu_help = self.menu_bar.addMenu('')
        self.act_help_guide = QAction('', self)
        self.act_help_about = QAction('', self)
        self.menu_help.addAction(self.act_help_guide)
        self.menu_help.addSeparator()
        self.menu_help.addAction(self.act_help_about)

        # Tabs
        self.tab_widget = QtWidgets.QTabWidget()
        root_layout.addWidget(self.tab_widget, 3)

        self.tab_file = QtWidgets.QWidget()
        self.tab_scene = QtWidgets.QWidget()
        self.tab_util = QtWidgets.QWidget()
        self.tab_widget.addTab(self.tab_file, '')
        self.tab_widget.addTab(self.tab_scene, '')
        self.tab_widget.addTab(self.tab_util, '')

        self._build_file_tab()
        self._build_scene_tab()
        self._build_util_tab()

        # Shared Log
        self.log_group = QtWidgets.QGroupBox()
        log_layout = QtWidgets.QVBoxLayout(self.log_group)
        log_layout.setContentsMargins(8, 8, 8, 8)
        self.log_edit = QtWidgets.QPlainTextEdit()
        self.log_edit.setReadOnly(True)
        self.log_edit.setMaximumHeight(135)
        log_layout.addWidget(self.log_edit)
        root_layout.addWidget(self.log_group, 1)

    def _build_file_tab(self):
        layout = QtWidgets.QVBoxLayout(self.tab_file)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        # 1. Target selection
        self.target_group = QtWidgets.QGroupBox()
        target_grid = QtWidgets.QGridLayout(self.target_group)

        self.lbl_target = QtWidgets.QLabel()
        self.target_edit = QtWidgets.QLineEdit()
        self.btn_current_scene = QtWidgets.QPushButton()
        self.btn_browse_target = QtWidgets.QPushButton()
        target_grid.addWidget(self.lbl_target, 0, 0)
        target_grid.addWidget(self.target_edit, 0, 1)
        target_grid.addWidget(self.btn_current_scene, 0, 2)
        target_grid.addWidget(self.btn_browse_target, 0, 3)

        self.lbl_project = QtWidgets.QLabel()
        self.project_edit = QtWidgets.QLineEdit()
        self.btn_browse_project = QtWidgets.QPushButton()
        self.btn_clear_project = QtWidgets.QPushButton()
        target_grid.addWidget(self.lbl_project, 1, 0)
        target_grid.addWidget(self.project_edit, 1, 1)
        target_grid.addWidget(self.btn_browse_project, 1, 2)
        target_grid.addWidget(self.btn_clear_project, 1, 3)
        layout.addWidget(self.target_group)

        # 2. Diagnostics
        self.diag_group = QtWidgets.QGroupBox()
        diag_layout = QtWidgets.QVBoxLayout(self.diag_group)

        self.btn_diagnose = QtWidgets.QPushButton()
        self.btn_diagnose.setMinimumHeight(28)
        diag_layout.addWidget(self.btn_diagnose)

        self.status_label = QtWidgets.QLabel()
        self.status_label.setContentsMargins(8, 6, 8, 6)
        self._set_label_style(self.status_label, '#444444', '#e0e0e0')
        diag_layout.addWidget(self.status_label)

        self.issue_tree = QtWidgets.QTreeWidget()
        self._configure_result_tree(self.issue_tree)
        self.issue_tree.setMinimumHeight(175)
        diag_layout.addWidget(self.issue_tree)
        layout.addWidget(self.diag_group, 1)

        # 3. Repair Options
        self.opts_group = QtWidgets.QGroupBox()
        opts_layout = QtWidgets.QGridLayout(self.opts_group)

        self.lbl_nan = QtWidgets.QLabel()
        self.combo_nan_action = QtWidgets.QComboBox()
        for val in _NAN_VALUES:
            self.combo_nan_action.addItem('', val)
        opts_layout.addWidget(self.lbl_nan, 0, 0)
        opts_layout.addWidget(self.combo_nan_action, 0, 1, 1, 2)

        self.chk_fix_counts_bom = QtWidgets.QCheckBox()
        self.chk_fix_counts_bom.setChecked(True)
        opts_layout.addWidget(self.chk_fix_counts_bom, 1, 0, 1, 3)

        self.chk_fix_renderer = QtWidgets.QCheckBox()
        self.chk_fix_renderer.setChecked(True)
        opts_layout.addWidget(self.chk_fix_renderer, 2, 0, 1, 3)

        self.chk_fix_backslash = QtWidgets.QCheckBox()
        self.chk_fix_backslash.setChecked(True)
        opts_layout.addWidget(self.chk_fix_backslash, 3, 0, 1, 3)

        self.chk_fix_paths = QtWidgets.QCheckBox()
        self.chk_fix_paths.setChecked(True)
        self.lbl_path_mode = QtWidgets.QLabel()
        self.combo_path_mode = QtWidgets.QComboBox()
        for val in _PATH_MODE_VALUES:
            self.combo_path_mode.addItem('', val)
        opts_layout.addWidget(self.chk_fix_paths, 4, 0)
        opts_layout.addWidget(self.lbl_path_mode, 4, 1, QtCore.Qt.AlignRight)
        opts_layout.addWidget(self.combo_path_mode, 4, 2)

        self.chk_backup = QtWidgets.QCheckBox()
        self.chk_backup.setChecked(True)
        opts_layout.addWidget(self.chk_backup, 5, 0, 1, 3)
        layout.addWidget(self.opts_group)

        # 4. Actions
        action_row = QtWidgets.QHBoxLayout()
        self.btn_repair = QtWidgets.QPushButton()
        self.btn_repair.setMinimumHeight(34)
        self.btn_repair.setStyleSheet('font-weight: bold;')
        self.btn_repair_reopen = QtWidgets.QPushButton()
        self.btn_repair_reopen.setMinimumHeight(34)
        self.btn_repair_reopen.setStyleSheet('font-weight: bold;')
        action_row.addWidget(self.btn_repair, 1)
        action_row.addWidget(self.btn_repair_reopen, 1)
        layout.addLayout(action_row)

    def _build_scene_tab(self):
        layout = QtWidgets.QVBoxLayout(self.tab_scene)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        self.btn_diagnose_scene = QtWidgets.QPushButton()
        self.btn_diagnose_scene.setMinimumHeight(28)
        layout.addWidget(self.btn_diagnose_scene)

        self.scene_status_label = QtWidgets.QLabel()
        self.scene_status_label.setContentsMargins(8, 6, 8, 6)
        self._set_label_style(self.scene_status_label, '#444444', '#e0e0e0')
        layout.addWidget(self.scene_status_label)

        self.scene_tree = QtWidgets.QTreeWidget()
        self._configure_result_tree(self.scene_tree)
        self.scene_tree.setMinimumHeight(180)
        layout.addWidget(self.scene_tree, 1)

        # Group 1: Guide Issues
        self.grp_guide_fix = QtWidgets.QGroupBox()
        g_grid = QtWidgets.QGridLayout(self.grp_guide_fix)
        self.btn_del_unassoc = QtWidgets.QPushButton()
        self.btn_reattach = QtWidgets.QPushButton()
        self.btn_select_bad_guides = QtWidgets.QPushButton()
        self.btn_delete_bad_guides = QtWidgets.QPushButton()
        g_grid.addWidget(self.btn_del_unassoc, 0, 0)
        g_grid.addWidget(self.btn_reattach, 0, 1)
        g_grid.addWidget(self.btn_select_bad_guides, 1, 0)
        g_grid.addWidget(self.btn_delete_bad_guides, 1, 1)
        layout.addWidget(self.grp_guide_fix)

        # Group 2: Guide Popping
        self.grp_popping = QtWidgets.QGroupBox()
        pop_row = QtWidgets.QHBoxLayout(self.grp_popping)
        self.lbl_uloc = QtWidgets.QLabel()
        self.spin_uloc = QtWidgets.QDoubleSpinBox()
        self.spin_uloc.setRange(0.0, 1.0)
        self.spin_uloc.setSingleStep(0.05)
        self.spin_uloc.setDecimals(3)
        self.spin_uloc.setValue(0.5)

        self.lbl_vloc = QtWidgets.QLabel()
        self.spin_vloc = QtWidgets.QDoubleSpinBox()
        self.spin_vloc.setRange(0.0, 1.0)
        self.spin_vloc.setSingleStep(0.05)
        self.spin_vloc.setDecimals(3)
        self.spin_vloc.setValue(0.5)

        self.btn_fix_popping = QtWidgets.QPushButton()
        pop_row.addWidget(self.lbl_uloc)
        pop_row.addWidget(self.spin_uloc)
        pop_row.addWidget(self.lbl_vloc)
        pop_row.addWidget(self.spin_vloc)
        pop_row.addWidget(self.btn_fix_popping, 1)
        layout.addWidget(self.grp_popping)

        # Group 3: Paint Tool, Viewport & Parent
        self.grp_paint_vp = QtWidgets.QGroupBox()
        pv_grid = QtWidgets.QGridLayout(self.grp_paint_vp)
        self.btn_lambert = QtWidgets.QPushButton()
        self.btn_cam_sel = QtWidgets.QPushButton()
        self.btn_def_mtl = QtWidgets.QPushButton()
        self.btn_sync_parent = QtWidgets.QPushButton()
        pv_grid.addWidget(self.btn_lambert, 0, 0)
        pv_grid.addWidget(self.btn_cam_sel, 0, 1)
        pv_grid.addWidget(self.btn_def_mtl, 1, 0)
        pv_grid.addWidget(self.btn_sync_parent, 1, 1)
        layout.addWidget(self.grp_paint_vp)

    def _build_util_tab(self):
        layout = QtWidgets.QVBoxLayout(self.tab_util)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        # Group 1: Safe Rename
        self.grp_rename = QtWidgets.QGroupBox()
        ren_grid = QtWidgets.QGridLayout(self.grp_rename)
        self.lbl_rename_type = QtWidgets.QLabel()
        self.combo_rename_type = QtWidgets.QComboBox()
        for val in _RENAME_TYPE_VALUES:
            self.combo_rename_type.addItem('', val)
        self.lbl_old_name = QtWidgets.QLabel()
        self.edit_old_name = QtWidgets.QLineEdit()
        self.lbl_new_name = QtWidgets.QLabel()
        self.edit_new_name = QtWidgets.QLineEdit()
        self.btn_apply_rename = QtWidgets.QPushButton()

        ren_grid.addWidget(self.lbl_rename_type, 0, 0)
        ren_grid.addWidget(self.combo_rename_type, 0, 1, 1, 2)
        ren_grid.addWidget(self.lbl_old_name, 1, 0)
        ren_grid.addWidget(self.edit_old_name, 1, 1, 1, 2)
        ren_grid.addWidget(self.lbl_new_name, 2, 0)
        ren_grid.addWidget(self.edit_new_name, 2, 1, 1, 2)
        ren_grid.addWidget(self.btn_apply_rename, 3, 0, 1, 3)
        layout.addWidget(self.grp_rename)

        # Group 2: XGen Scaling
        self.grp_scale = QtWidgets.QGroupBox()
        sc_grid = QtWidgets.QGridLayout(self.grp_scale)
        self.lbl_scale_col = QtWidgets.QLabel()
        self.combo_scale_col = QtWidgets.QComboBox()
        self.btn_refresh_col = QtWidgets.QPushButton()
        self.lbl_scale_factor = QtWidgets.QLabel()
        self.spin_scale_factor = QtWidgets.QDoubleSpinBox()
        self.spin_scale_factor.setRange(0.001, 1000.0)
        self.spin_scale_factor.setDecimals(4)
        self.spin_scale_factor.setSingleStep(0.1)
        self.spin_scale_factor.setValue(1.0)
        self.btn_apply_scale = QtWidgets.QPushButton()
        self.lbl_stray_note = QtWidgets.QLabel()
        self.lbl_stray_note.setStyleSheet('color: #e0a84c;')

        sc_grid.addWidget(self.lbl_scale_col, 0, 0)
        sc_grid.addWidget(self.combo_scale_col, 0, 1)
        sc_grid.addWidget(self.btn_refresh_col, 0, 2)
        sc_grid.addWidget(self.lbl_scale_factor, 1, 0)
        sc_grid.addWidget(self.spin_scale_factor, 1, 1)
        sc_grid.addWidget(self.btn_apply_scale, 1, 2)
        sc_grid.addWidget(self.lbl_stray_note, 2, 0, 1, 3)
        layout.addWidget(self.grp_scale)

        # Group 3: Expression Presets
        self.grp_expr = QtWidgets.QGroupBox()
        ex_grid = QtWidgets.QGridLayout(self.grp_expr)
        self.lbl_preset = QtWidgets.QLabel()
        self.combo_preset = QtWidgets.QComboBox()
        for key in _PRESET_KEYS:
            self.combo_preset.addItem(key, key)
        self.btn_copy_expr = QtWidgets.QPushButton()
        self.expr_preview = QtWidgets.QPlainTextEdit()
        self.expr_preview.setReadOnly(True)
        self.expr_preview.setMaximumHeight(110)

        ex_grid.addWidget(self.lbl_preset, 0, 0)
        ex_grid.addWidget(self.combo_preset, 0, 1)
        ex_grid.addWidget(self.btn_copy_expr, 0, 2)
        ex_grid.addWidget(self.expr_preview, 1, 0, 1, 3)
        layout.addWidget(self.grp_expr, 1)

    def _connect_signals(self):
        # Language & Help menus
        self.act_lang_ko.triggered.connect(lambda: self._set_language('ko'))
        self.act_lang_en.triggered.connect(lambda: self._set_language('en'))
        self.act_help_guide.triggered.connect(self._open_help_html)
        self.act_help_about.triggered.connect(self._show_about)

        # Tab 1
        self.btn_current_scene.clicked.connect(lambda: self._load_current_scene_target(quiet=False))
        self.btn_browse_target.clicked.connect(self._browse_target)
        self.btn_browse_project.clicked.connect(self._browse_project)
        self.btn_clear_project.clicked.connect(lambda: self.project_edit.clear())
        self.btn_diagnose.clicked.connect(self.run_diagnose)
        self.chk_fix_paths.toggled.connect(self.combo_path_mode.setEnabled)
        self.btn_repair.clicked.connect(self.run_repair_files)
        self.btn_repair_reopen.clicked.connect(self.run_repair_and_reopen)

        # Tab 2
        self.btn_diagnose_scene.clicked.connect(self.run_diagnose_scene_only)
        self.btn_del_unassoc.clicked.connect(self._on_delete_unassociated_guides)
        self.btn_reattach.clicked.connect(self._on_reattach_guides)
        self.btn_select_bad_guides.clicked.connect(self.select_bad_guides)
        self.btn_delete_bad_guides.clicked.connect(self.delete_bad_guides)
        self.btn_fix_popping.clicked.connect(self._on_fix_popping)
        self.btn_lambert.clicked.connect(self._on_assign_lambert)
        self.btn_cam_sel.clicked.connect(self._on_disable_camera_sel)
        self.btn_def_mtl.clicked.connect(self._on_disable_default_mtl)
        self.btn_sync_parent.clicked.connect(self._on_sync_palette_parent)

        # Tab 3
        self.btn_apply_rename.clicked.connect(self._on_apply_safe_rename)
        self.btn_refresh_col.clicked.connect(self._refresh_collections)
        self.btn_apply_scale.clicked.connect(self._on_apply_scale)
        self.combo_preset.currentIndexChanged.connect(self._on_preset_changed)
        self.btn_copy_expr.clicked.connect(self._on_copy_preset)

    # ------------------------------------------------------------------
    # Language & Retranslation
    # ------------------------------------------------------------------
    def _tr(self, key, **kwargs):
        lang_map = _TR.get(self._lang, _TR['en'])
        text = lang_map.get(key, key)
        return text.format(**kwargs) if kwargs else text

    def _set_language(self, lang):
        if lang not in _TR:
            return
        self._lang = lang
        save_language(lang)
        self.act_lang_ko.setChecked(lang == 'ko')
        self.act_lang_en.setChecked(lang == 'en')
        self._retranslate_ui()

    def _retranslate_ui(self):
        t = _TR[self._lang]
        self.setWindowTitle(t['win_title'])

        # Menus
        self.menu_lang.setTitle(t['menu_lang'])
        self.act_lang_ko.setText(t['lang_ko'])
        self.act_lang_en.setText(t['lang_en'])
        self.menu_help.setTitle(t['menu_help'])
        self.act_help_guide.setText(t['help_guide'])
        self.act_help_guide.setToolTip(t['help_guide_tt'])
        self.act_help_about.setText(t['help_about'])

        # Tabs
        self.tab_widget.setTabText(0, t['tab_file'])
        self.tab_widget.setTabToolTip(0, t['tab_file_tt'])
        self.tab_widget.setTabText(1, t['tab_scene'])
        self.tab_widget.setTabToolTip(1, t['tab_scene_tt'])
        self.tab_widget.setTabText(2, t['tab_util'])
        self.tab_widget.setTabToolTip(2, t['tab_util_tt'])

        # Tab 1
        self.target_group.setTitle(t['grp_target'])
        self.lbl_target.setText(t['lbl_target'])
        self.target_edit.setPlaceholderText(t['target_ph'])
        self.target_edit.setToolTip(t['target_tt'])
        self.btn_current_scene.setText(t['btn_cur_scene'])
        self.btn_current_scene.setToolTip(t['btn_cur_scene_tt'])
        self.btn_browse_target.setText(t['btn_browse_target'])
        self.btn_browse_target.setToolTip(t['btn_browse_target_tt'])
        self.lbl_project.setText(t['lbl_proj'])
        self.project_edit.setPlaceholderText(t['proj_ph'])
        self.project_edit.setToolTip(t['proj_tt'])
        self.btn_browse_project.setText(t['btn_browse_proj'])
        self.btn_browse_project.setToolTip(t['btn_browse_proj_tt'])
        self.btn_clear_project.setText(t['btn_clear_proj'])
        self.btn_clear_project.setToolTip(t['btn_clear_proj_tt'])

        self.diag_group.setTitle(t['grp_diag'])
        self.btn_diagnose.setText(t['btn_diagnose'])
        self.btn_diagnose.setToolTip(t['btn_diagnose_tt'])
        self.status_label.setText(t['status_ready'])
        self.issue_tree.setHeaderLabels(list(t['tree_headers']))
        self.issue_tree.setToolTip(t['tree_tt'])

        self.opts_group.setTitle(t['grp_opts'])
        self.lbl_nan.setText(t['lbl_nan'])
        for i, label in enumerate(t['nan_items']):
            self.combo_nan_action.setItemText(i, label)
        self.combo_nan_action.setToolTip(t['nan_tt'])
        self.chk_fix_counts_bom.setText(t['chk_counts_bom'])
        self.chk_fix_counts_bom.setToolTip(t['chk_counts_bom_tt'])
        self.chk_fix_renderer.setText(t['chk_renderer'])
        self.chk_fix_renderer.setToolTip(t['chk_renderer_tt'])
        self.chk_fix_backslash.setText(t['chk_backslash'])
        self.chk_fix_backslash.setToolTip(t['chk_backslash_tt'])
        self.chk_fix_paths.setText(t['chk_paths'])
        self.chk_fix_paths.setToolTip(t['chk_paths_tt'])
        self.lbl_path_mode.setText(t['lbl_path_mode'])
        for i, label in enumerate(t['path_mode_items']):
            self.combo_path_mode.setItemText(i, label)
        self.combo_path_mode.setToolTip(t['path_mode_tt'])
        self.chk_backup.setText(t['chk_backup'])
        self.chk_backup.setToolTip(t['chk_backup_tt'])

        self.btn_repair.setText(t['btn_repair'])
        self.btn_repair.setToolTip(t['btn_repair_tt'])
        self.btn_repair_reopen.setText(t['btn_repair_reopen'])
        self.btn_repair_reopen.setToolTip(t['btn_repair_reopen_tt'])

        # Tab 2
        self.btn_diagnose_scene.setText(t['btn_diag_scene'])
        self.btn_diagnose_scene.setToolTip(t['btn_diag_scene_tt'])
        self.scene_status_label.setText(t['scene_status_ready'])
        self.scene_tree.setHeaderLabels(list(t['tree_headers']))
        self.scene_tree.setToolTip(t['tree_tt'])

        self.grp_guide_fix.setTitle(t['grp_guide_fix'])
        self.btn_del_unassoc.setText(t['btn_del_unassoc'])
        self.btn_del_unassoc.setToolTip(t['btn_del_unassoc_tt'])
        self.btn_reattach.setText(t['btn_reattach'])
        self.btn_reattach.setToolTip(t['btn_reattach_tt'])
        self.btn_select_bad_guides.setText(t['btn_sel_degen'])
        self.btn_select_bad_guides.setToolTip(t['btn_sel_degen_tt'])
        self.btn_delete_bad_guides.setText(t['btn_del_degen'])
        self.btn_delete_bad_guides.setToolTip(t['btn_del_degen_tt'])

        self.grp_popping.setTitle(t['grp_popping'])
        self.lbl_uloc.setText(t['lbl_uloc'])
        self.spin_uloc.setToolTip(t['uloc_tt'])
        self.lbl_vloc.setText(t['lbl_vloc'])
        self.spin_vloc.setToolTip(t['vloc_tt'])
        self.btn_fix_popping.setText(t['btn_fix_popping'])
        self.btn_fix_popping.setToolTip(t['btn_fix_popping_tt'])

        self.grp_paint_vp.setTitle(t['grp_paint_vp'])
        self.btn_lambert.setText(t['btn_lambert'])
        self.btn_lambert.setToolTip(t['btn_lambert_tt'])
        self.btn_cam_sel.setText(t['btn_cam_sel'])
        self.btn_cam_sel.setToolTip(t['btn_cam_sel_tt'])
        self.btn_def_mtl.setText(t['btn_def_mtl'])
        self.btn_def_mtl.setToolTip(t['btn_def_mtl_tt'])
        self.btn_sync_parent.setText(t['btn_sync_parent'])
        self.btn_sync_parent.setToolTip(t['btn_sync_parent_tt'])

        # Tab 3
        self.grp_rename.setTitle(t['grp_rename'])
        self.lbl_rename_type.setText(t['lbl_rename_type'])
        for i, label in enumerate(t['rename_items']):
            self.combo_rename_type.setItemText(i, label)
        self.combo_rename_type.setToolTip(t['rename_type_tt'])
        self.lbl_old_name.setText(t['lbl_old_name'])
        self.edit_old_name.setPlaceholderText(t['old_name_ph'])
        self.edit_old_name.setToolTip(t['old_name_tt'])
        self.lbl_new_name.setText(t['lbl_new_name'])
        self.edit_new_name.setPlaceholderText(t['new_name_ph'])
        self.edit_new_name.setToolTip(t['new_name_tt'])
        self.btn_apply_rename.setText(t['btn_apply_rename'])
        self.btn_apply_rename.setToolTip(t['btn_apply_rename_tt'])

        self.grp_scale.setTitle(t['grp_scale'])
        self.lbl_scale_col.setText(t['lbl_scale_col'])
        self.combo_scale_col.setToolTip(t['scale_col_tt'])
        self.btn_refresh_col.setText(t['btn_refresh_col'])
        self.btn_refresh_col.setToolTip(t['btn_refresh_col_tt'])
        self.lbl_scale_factor.setText(t['lbl_scale_factor'])
        self.spin_scale_factor.setToolTip(t['scale_factor_tt'])
        self.btn_apply_scale.setText(t['btn_apply_scale'])
        self.btn_apply_scale.setToolTip(t['btn_apply_scale_tt'])
        self.lbl_stray_note.setText(t['lbl_stray_note'])

        self.grp_expr.setTitle(t['grp_expr'])
        self.lbl_preset.setText(t['lbl_preset'])
        self.combo_preset.setToolTip(t['preset_tt'])
        self.expr_preview.setToolTip(t['preset_preview_tt'])
        self.btn_copy_expr.setText(t['btn_copy_expr'])
        self.btn_copy_expr.setToolTip(t['btn_copy_expr_tt'])

        # Log
        self.log_group.setTitle(t['grp_log'])
        self.log_edit.setToolTip(t['log_tt'])

        self._fit_tree_columns(self.issue_tree)
        self._fit_tree_columns(self.scene_tree)

    # ------------------------------------------------------------------
    # Drag & Drop & Help
    # ------------------------------------------------------------------
    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                local = url.toLocalFile()
                if local and (
                    os.path.isdir(local)
                    or os.path.splitext(local)[1].lower() in ('.xgen', '.mb', '.ma')
                ):
                    event.acceptProposedAction()
                    return
        event.ignore()

    def dropEvent(self, event):
        for url in event.mimeData().urls():
            local = url.toLocalFile()
            if local:
                self.target_edit.setText(local.replace('\\', '/'))
                self.tab_widget.setCurrentIndex(0)
                self.run_diagnose()
                break

    def _open_help_html(self):
        help_path = os.path.normpath(HELP_HTML_PATH)
        if not os.path.isfile(help_path):
            QtWidgets.QMessageBox.warning(self, self._tr('win_title'), f'Help file not found:\n{help_path}')
            return
        url = QtCore.QUrl.fromLocalFile(help_path)
        opened = QtGui.QDesktopServices.openUrl(url)
        if not opened:
            webbrowser.open(url.toString())

    def _show_about(self):
        QtWidgets.QMessageBox.information(self, self._tr('win_title'), self._tr('msg_about'))

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _set_label_style(self, label, bg_hex, fg_hex='#ffffff'):
        label.setStyleSheet(
            f'QLabel {{ background-color: {bg_hex}; color: {fg_hex}; '
            f'border-radius: 3px; font-weight: bold; }}'
        )

    def _append_log(self, text):
        self.log_edit.appendPlainText(text)

    def _load_current_scene_target(self, quiet=False):
        scene_name = cmds.file(q=True, sceneName=True) or ''
        if scene_name:
            self.target_edit.setText(scene_name.replace('\\', '/'))
            if not quiet:
                self._append_log(f'[Scene] Target set to current scene: {scene_name}')
        elif not quiet:
            self._append_log('[Scene] Current scene is unsaved/empty.')

    def _browse_target(self):
        start_dir = self.target_edit.text().strip()
        if start_dir and os.path.exists(start_dir):
            start_dir = start_dir if os.path.isdir(start_dir) else os.path.dirname(start_dir)
        else:
            start_dir = cmds.workspace(q=True, rootDirectory=True) or ''
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self,
            'Select Maya Scene or XGen File',
            start_dir,
            'Maya / XGen Files (*.mb *.ma *.xgen);;All Files (*.*)',
        )
        if path:
            self.target_edit.setText(path.replace('\\', '/'))

    def _browse_project(self):
        start_dir = self.project_edit.text().strip() or (cmds.workspace(q=True, rootDirectory=True) or '')
        path = QtWidgets.QFileDialog.getExistingDirectory(self, 'Select Maya Project Directory', start_dir)
        if path:
            self.project_edit.setText(path.replace('\\', '/'))

    def _configure_result_tree(self, tree):
        tree.setRootIsDecorated(True)
        tree.setAlternatingRowColors(True)
        tree.setTextElideMode(QtCore.Qt.ElideNone)
        tree.setHorizontalScrollMode(QtWidgets.QAbstractItemView.ScrollPerPixel)
        tree.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAsNeeded)
        header = tree.header()
        header.setSectionResizeMode(QtWidgets.QHeaderView.Interactive)
        header.setStretchLastSection(False)
        header.setMinimumSectionSize(60)
        tree.itemExpanded.connect(lambda _item, t=tree: self._fit_tree_columns(t))
        tree.itemCollapsed.connect(lambda _item, t=tree: self._fit_tree_columns(t))

    def _fit_tree_columns(self, tree):
        for col in range(tree.columnCount()):
            tree.resizeColumnToContents(col)
            tree.setColumnWidth(col, tree.columnWidth(col) + 18)

    def _add_tree_item(self, tree, parent, severity, target, issue, details):
        item = QtWidgets.QTreeWidgetItem([severity, target, issue, details])
        for col, text in enumerate((severity, target, issue, details)):
            item.setToolTip(col, str(text))
        color = _SEVERITY_COLORS.get(severity)
        if color:
            item.setForeground(0, QtGui.QBrush(QtGui.QColor(color)))
        if parent is None:
            tree.addTopLevelItem(item)
        else:
            parent.addChild(item)
        return item

    def _populate_scene_tree(self, tree, scene_diag):
        errors = 0
        warnings = 0
        self._last_scene_diag = scene_diag
        self._last_scene_bad_guides = [g['transform'] for g in scene_diag.get('bad_guides', [])]
        self._last_parent_mismatches = list(scene_diag.get('parent_mismatches', []))

        scene_name = os.path.basename(scene_diag['scene_path']) if scene_diag.get('scene_path') else '<unsaved>'
        scene_root = self._add_tree_item(
            tree,
            None,
            'INFO',
            f'Scene: {scene_name}',
            f"xgenToolkit={'Loaded' if scene_diag.get('xgen_loaded') else 'Not Loaded'}",
            f"Workspace: {scene_diag.get('workspace', '')}",
        )

        for pal in scene_diag.get('palettes', []):
            if not pal['imported']:
                errors += 1
                self._add_tree_item(
                    tree, scene_root, 'ERROR', pal['node'], 'PALETTE_IMPORT_FAILED',
                    f"xfn={pal['xfn']} (file_exists={pal['xgen_file_exists']})",
                )
            else:
                self._add_tree_item(
                    tree, scene_root, 'OK', pal['node'], 'PALETTE_IMPORTED', f"xfn={pal['xfn']}",
                )

        for item in scene_diag.get('unassociated_guides', []):
            errors += 1
            self._add_tree_item(
                tree, scene_root, 'ERROR', item['transform'].split('|')[-1],
                'UNASSOCIATED_GUIDE', f"{item['transform']} has no xgmMakeGuide",
            )

        for item in scene_diag.get('disconnected_guides', []):
            errors += 1
            self._add_tree_item(
                tree, scene_root, 'ERROR', item['transform'].split('|')[-1],
                'DISCONNECTED_GUIDE', f"{item['shape']}.inputMesh is disconnected ({item['make_guide']})",
            )

        for bad in scene_diag.get('bad_guides', []):
            warnings += 1
            self._add_tree_item(
                tree, scene_root, 'WARNING', bad['transform'].split('|')[-1],
                'DEGENERATE_SCENE_GUIDE', f"{bad['transform']} ({', '.join(bad['reasons'])})",
            )

        for scalp in scene_diag.get('non_lambert_scalps', []):
            warnings += 1
            self._add_tree_item(
                tree, scene_root, 'WARNING', scalp['mesh'].split('|')[-1],
                'NON_LAMBERT_SCALP',
                f"Shader '{scalp['shader']}' ({scalp['shader_type']}) can fail XGen Paint Tool",
            )

        if scene_diag.get('camera_based_selection'):
            warnings += 1
            self._add_tree_item(
                tree, scene_root, 'WARNING', 'Preferences', 'CAMERA_BASED_SELECTION_ON',
                'Camera-based selection blocks selecting XGen guides.',
            )

        for panel in scene_diag.get('default_material_panels', []):
            warnings += 1
            self._add_tree_item(
                tree, scene_root, 'WARNING', panel, 'USE_DEFAULT_MATERIAL_ON',
                'Viewport Use Default Material hides XGen primitives.',
            )

        for mm in scene_diag.get('parent_mismatches', []):
            warnings += 1
            self._add_tree_item(
                tree, scene_root, 'WARNING', mm['palette'], 'PALETTE_PARENT_MISMATCH',
                f"scene parent={mm['scene_parent']!r}, .xgen parent={mm['xgen_parent']!r}",
            )

        for od in scene_diag.get('onedrive_paths', []):
            warnings += 1
            self._add_tree_item(
                tree, scene_root, 'WARNING', 'OneDrive', 'ONEDRIVE_PATH',
                f'OneDrive path detected: {od}',
            )

        for mg in scene_diag.get('orphan_make_guides', []):
            warnings += 1
            self._add_tree_item(
                tree, scene_root, 'WARNING', mg, 'ORPHAN_MAKE_GUIDE',
                'xgmMakeGuide has no connected xgmSplineGuide.',
            )

        scene_root.setExpanded(True)
        return errors, warnings

    # ------------------------------------------------------------------
    # Tab 1 Actions
    # ------------------------------------------------------------------
    def run_diagnose(self):
        self.issue_tree.clear()
        self.scene_tree.clear()
        target = self.target_edit.text().strip()
        project_dir = self.project_edit.text().strip() or None

        total_errors = 0
        total_warnings = 0

        if target:
            xgen_files, missing_xfn = xgen_fixer.find_related_xgen_files(target)
            for missing in missing_xfn:
                total_errors += 1
                self._add_tree_item(
                    self.issue_tree, None, 'ERROR', os.path.basename(target), 'MISSING_XGEN_FILE',
                    f"Scene references '{missing}', which was not found next to scene.",
                )

            if not xgen_files:
                total_warnings += 1
                self._add_tree_item(
                    self.issue_tree, None, 'WARNING', os.path.basename(target) or target,
                    'NO_XGEN_FILES', 'No .xgen files found for the specified target.',
                )

            for fpath in xgen_files:
                rep = xgen_fixer.diagnose_xgen_file(fpath, project_dir=project_dir)
                file_sev = 'ERROR' if rep.has_errors else ('WARNING' if rep.has_warnings else 'OK')
                summary = (
                    f"palette={rep.palette_name or '?'} | guides={rep.total_guides_by_desc} | "
                    f"EOL={rep.line_ending} | BOM={rep.has_bom}"
                )
                file_root = self._add_tree_item(
                    self.issue_tree, None, file_sev, os.path.basename(fpath), 'XGEN_FILE', summary
                )
                for iss in rep.issues:
                    if iss.severity == 'ERROR':
                        total_errors += 1
                    elif iss.severity == 'WARNING':
                        total_warnings += 1
                    loc = f'L{iss.line_no}' if iss.line_no else '-'
                    self._add_tree_item(self.issue_tree, file_root, iss.severity, loc, iss.code, iss.message)

                if not rep.issues:
                    self._add_tree_item(self.issue_tree, file_root, 'OK', '-', 'CLEAN', 'No issues detected.')
                file_root.setExpanded(True)

        try:
            scene_diag = xgen_fixer.diagnose_maya_scene()
            s_err1, s_warn1 = self._populate_scene_tree(self.issue_tree, scene_diag)
            s_err2, s_warn2 = self._populate_scene_tree(self.scene_tree, scene_diag)
            total_errors += s_err1
            total_warnings += s_warn1
            self._update_scene_status_banner(s_err2, s_warn2)
        except Exception as exc:
            self._append_log(f'[Diagnose Scene Error] {exc}')

        if total_errors > 0:
            self._set_label_style(self.status_label, '#a94442')
            self.status_label.setText(self._tr('status_err', err=total_errors, warn=total_warnings))
        elif total_warnings > 0:
            self._set_label_style(self.status_label, '#c07d1c')
            self.status_label.setText(self._tr('status_warn', warn=total_warnings))
        else:
            self._set_label_style(self.status_label, '#3c763d')
            self.status_label.setText(self._tr('status_ok'))

        self._fit_tree_columns(self.issue_tree)
        self._fit_tree_columns(self.scene_tree)
        self._append_log(f'[Diagnose] Completed (errors={total_errors}, warnings={total_warnings}).')

    def _update_scene_status_banner(self, s_err, s_warn):
        if s_err > 0:
            self._set_label_style(self.scene_status_label, '#a94442')
            self.scene_status_label.setText(self._tr('scene_status_err', err=s_err, warn=s_warn))
        elif s_warn > 0:
            self._set_label_style(self.scene_status_label, '#c07d1c')
            self.scene_status_label.setText(self._tr('scene_status_warn', warn=s_warn))
        else:
            self._set_label_style(self.scene_status_label, '#3c763d')
            self.scene_status_label.setText(self._tr('scene_status_ok'))

    def run_diagnose_scene_only(self):
        self.scene_tree.clear()
        try:
            scene_diag = xgen_fixer.diagnose_maya_scene()
            s_err, s_warn = self._populate_scene_tree(self.scene_tree, scene_diag)
            self._update_scene_status_banner(s_err, s_warn)
            self._fit_tree_columns(self.scene_tree)
            self._append_log(f'[Diagnose Scene] errors={s_err}, warnings={s_warn}.')
        except Exception as exc:
            self._set_label_style(self.scene_status_label, '#a94442')
            self.scene_status_label.setText(f'Failed to diagnose scene: {exc}')
            self._append_log(f'[Diagnose Scene Error] {exc}')

    def _repair_target_files(self):
        target = self.target_edit.text().strip()
        if not target:
            QtWidgets.QMessageBox.warning(self, self._tr('win_title'), self._tr('msg_select_target'))
            return []

        xgen_files, missing_xfn = xgen_fixer.find_related_xgen_files(target)
        for m in missing_xfn:
            self._append_log(f'[Warning] Referenced .xgen missing: {m}')

        if not xgen_files:
            QtWidgets.QMessageBox.warning(self, self._tr('win_title'), self._tr('msg_no_xgen', target=target))
            return []

        nan_action = self.combo_nan_action.currentData()
        path_mode = self.combo_path_mode.currentData()
        fix_counts_bom = self.chk_fix_counts_bom.isChecked()
        fix_renderer = self.chk_fix_renderer.isChecked()
        fix_backslash = self.chk_fix_backslash.isChecked()
        fix_paths = self.chk_fix_paths.isChecked()
        create_backup = self.chk_backup.isChecked()
        project_dir = self.project_edit.text().strip() or None

        results = []
        for fpath in xgen_files:
            res = xgen_fixer.repair_xgen_file(
                fpath,
                nan_action=nan_action,
                fix_counts=fix_counts_bom,
                fix_bom=fix_counts_bom,
                fix_paths=fix_paths,
                path_mode=path_mode,
                project_dir=project_dir,
                create_backup=create_backup,
                fix_renderer=fix_renderer,
                fix_backslashes=fix_backslash,
            )
            results.append(res)
            for msg in res.messages:
                self._append_log(f'[Repair] {msg}')
        return results

    def run_repair_files(self):
        if self._repair_target_files():
            self.run_diagnose()

    def run_repair_and_reopen(self):
        target = self.target_edit.text().strip()
        ext = os.path.splitext(target)[1].lower()
        if ext not in ('.mb', '.ma') or not os.path.isfile(target):
            cur_scene = cmds.file(q=True, sceneName=True) or ''
            if cur_scene and os.path.isfile(cur_scene):
                target = cur_scene
            else:
                QtWidgets.QMessageBox.warning(self, self._tr('win_title'), self._tr('msg_need_scene'))
                return

        if cmds.file(q=True, modified=True):
            reply = QtWidgets.QMessageBox.question(
                self,
                self._tr('win_title'),
                self._tr('msg_unsaved'),
                QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No | QtWidgets.QMessageBox.Cancel,
                QtWidgets.QMessageBox.No,
            )
            if reply == QtWidgets.QMessageBox.Cancel:
                return
            if reply == QtWidgets.QMessageBox.Yes:
                cmds.file(save=True, force=True)

        results = self._repair_target_files()
        if not results:
            return

        project_dir = self.project_edit.text().strip() or None
        if not project_dir and results[0].post_report:
            project_dir = results[0].post_report.detected_project_dir

        try:
            sync_diag = xgen_fixer.reopen_and_sync_scene(
                target,
                project_dir=project_dir,
                cleanup_degenerate=True,
                save_after=False,
            )
            cleanup = sync_diag.get('cleanup', {})
            self._append_log(
                f"[Reopen] Opened {target} | imported={sync_diag.get('imported_palettes')} | "
                f"cleaned_guides={cleanup.get('deleted_guides', [])}"
            )
        except Exception as exc:
            self._append_log(f'[Reopen Error] {exc}')
            QtWidgets.QMessageBox.critical(self, self._tr('win_title'), f'Failed to reopen scene:\n{exc}')

        self._refresh_collections()
        self.run_diagnose()

    # ------------------------------------------------------------------
    # Tab 2 Actions
    # ------------------------------------------------------------------
    def _on_delete_unassociated_guides(self):
        deleted = xgen_fixer.delete_unassociated_guides()
        self._append_log(f'[Scene] Deleted unassociated guides: {deleted}')
        self.run_diagnose_scene_only()

    def _on_reattach_guides(self):
        connected = xgen_fixer.reattach_guides_to_scalp()
        self._append_log(f'[Scene] Re-attached {len(connected)} guide(s): {connected}')
        self.run_diagnose_scene_only()

    def select_bad_guides(self):
        existing = [g for g in self._last_scene_bad_guides if cmds.objExists(g)]
        if existing:
            cmds.select(existing, r=True)
            self._append_log(f'[Scene] Selected {len(existing)} degenerate guide(s).')
        else:
            self._append_log('[Scene] No degenerate guides detected. Click Diagnose Current Scene first.')

    def delete_bad_guides(self):
        res = xgen_fixer.cleanup_scene_bad_guides()
        self._append_log(
            f"[Scene] Deleted degenerate guides={res['deleted_guides']}, orphan xgmMakeGuide={res['deleted_make_guides']}"
        )
        self.run_diagnose_scene_only()

    def _on_fix_popping(self):
        updated = xgen_fixer.fix_guide_popping(
            u_loc=self.spin_uloc.value(),
            v_loc=self.spin_vloc.value(),
        )
        if not updated:
            self._append_log('[Scene] No XGen guide selected. Select guide(s) in viewport first.')
            return
        self._append_log(f'[Scene] Updated ULoc/VLoc on {len(updated)} guide(s).')
        self.run_diagnose_scene_only()

    def _on_assign_lambert(self):
        assigned = xgen_fixer.assign_lambert_to_scalp()
        self._append_log(f'[Scene] Assigned lambert1 to scalp mesh(es): {assigned}')
        self.run_diagnose_scene_only()

    def _on_disable_camera_sel(self):
        res = xgen_fixer.fix_viewport_and_selection_prefs(disable_camera_sel=True, disable_default_mtl=False)
        self._append_log(f"[Scene] Camera-based selection disabled: {res['camera_based_selection_disabled']}")
        self.run_diagnose_scene_only()

    def _on_disable_default_mtl(self):
        res = xgen_fixer.fix_viewport_and_selection_prefs(disable_camera_sel=False, disable_default_mtl=True)
        self._append_log(f"[Scene] Disabled Use Default Material on panels: {res['panels_updated']}")
        self.run_diagnose_scene_only()

    def _on_sync_palette_parent(self):
        diag = xgen_fixer.diagnose_maya_scene()
        mismatches = diag.get('parent_mismatches', [])
        if not mismatches:
            self._append_log('[Scene] No Palette parent mismatches found.')
            return
        create_backup = self.chk_backup.isChecked()
        for mm in mismatches:
            res = xgen_fixer.fix_palette_parent_in_xgen(
                mm['xgen_path'], mm['scene_parent'], create_backup=create_backup
            )
            self._append_log(
                f"[Parent Sync] {mm['palette']} -> {mm['scene_parent']!r} (modified={res['modified']})"
            )
        self.run_diagnose_scene_only()

    # ------------------------------------------------------------------
    # Tab 3 Actions
    # ------------------------------------------------------------------
    def _on_apply_safe_rename(self):
        target = self.target_edit.text().strip()
        old_name = self.edit_old_name.text().strip()
        new_name = self.edit_new_name.text().strip()
        if not target:
            QtWidgets.QMessageBox.warning(self, self._tr('win_title'), self._tr('msg_select_target'))
            return
        if not old_name or not new_name:
            QtWidgets.QMessageBox.warning(self, self._tr('win_title'), self._tr('msg_need_names'))
            return

        xgen_files, _ = xgen_fixer.find_related_xgen_files(target)
        if not xgen_files:
            QtWidgets.QMessageBox.warning(self, self._tr('win_title'), self._tr('msg_no_xgen', target=target))
            return

        rtype = self.combo_rename_type.currentData()
        project_dir = self.project_edit.text().strip() or None
        create_backup = self.chk_backup.isChecked()
        total_lines = 0

        for fpath in xgen_files:
            if rtype == 'scalp':
                res = xgen_fixer.rename_scalp_mesh_files(
                    fpath, old_name, new_name, project_dir=project_dir, create_backup=create_backup
                )
            elif rtype == 'description':
                res = xgen_fixer.rename_description_files(
                    fpath, old_name, new_name, project_dir=project_dir, create_backup=create_backup
                )
            else:
                res = xgen_fixer.rename_collection_files(
                    fpath, old_name, new_name, project_dir=project_dir, create_backup=create_backup
                )
            total_lines += res.get('replaced_lines', 0)
            self._append_log(f'[Safe Rename ({rtype})] {res}')

        QtWidgets.QMessageBox.information(
            self, self._tr('win_title'), self._tr('msg_rename_done', lines=total_lines)
        )
        self.run_diagnose()

    def _refresh_collections(self):
        self.combo_scale_col.clear()
        try:
            import xgenm as xg
            pals = list(xg.palettes() or [])
        except Exception:
            pals = []
        self.combo_scale_col.addItem('All', None)
        for p in pals:
            self.combo_scale_col.addItem(p, p)

    def _on_apply_scale(self):
        factor = self.spin_scale_factor.value()
        pal = self.combo_scale_col.currentData()
        try:
            res = xgen_fixer.scale_xgen_descriptions(factor, palette=pal)
            self._append_log(
                f"[Scale] factor={factor} | scaled_guides={res['scaled_guides_count']} | "
                f"updated_widths={len(res['updated_widths'])} | {res['note']}"
            )
        except Exception as exc:
            self._append_log(f'[Scale Error] {exc}')
            QtWidgets.QMessageBox.warning(self, self._tr('win_title'), str(exc))

    def _on_preset_changed(self):
        key = self.combo_preset.currentData()
        self.expr_preview.setPlainText(xgen_fixer.EXPRESSION_PRESETS.get(key, ''))

    def _on_copy_preset(self):
        cb = QtWidgets.QApplication.clipboard()
        cb.setText(self.expr_preview.toPlainText())
        key = self.combo_preset.currentData()
        self._append_log(f"[Preset] Copied '{key}' expression to clipboard.")


def show_ui():
    """Show XGen Fixer dialog, replacing any existing instance."""
    main_win = _get_maya_main_window()
    if main_win:
        for child in main_win.findChildren(QtWidgets.QDialog, WINDOW_OBJECT_NAME):
            child.close()
            child.deleteLater()

    dlg = XGenFixerDialog(parent=main_win)
    dlg.show()
    return dlg
