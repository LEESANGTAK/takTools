"""Constants and preferences management for Tak Tools shelf dock."""

from configparser import ConfigParser
from dataclasses import dataclass
import os

MODULE_NAME = 'takTools'
TOOL_NAME = 'Tak Tools'
VERSION_MAJOR = 3
VERSION_MINOR = 0
VERSION_MICRO = 0

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if MODULE_NAME in _THIS_DIR:
    MODULE_PATH = _THIS_DIR.split(MODULE_NAME, 1)[0] + MODULE_NAME
else:
    MODULE_PATH = os.path.abspath(os.path.join(_THIS_DIR, '..', '..', '..'))

MODULE_PATH_POSIX = MODULE_PATH.replace('\\', '/')
PREFERENCES_FILE_PATH = '{}/data/preferences.ini'.format(MODULE_PATH_POSIX)
SHELVES_DATA_PATH = '{}/data/shelves'.format(MODULE_PATH_POSIX)
DEFAULT_ICONS_DIR = '{}/icons'.format(MODULE_PATH_POSIX)
HELP_HTML_PATH = '{}/docs/help.html'.format(MODULE_PATH_POSIX)

DEFAULT_ICON_SIZE = 45
ICON_DEFAULT = 'commandButton.png'
SHELF_DEFAULT_NAME = 'Tab_Frame'
SHELF_BUTTON_DEFAULT_LABEL = 'User_Script'
COMMON_SHELF_ID = 'Common'

MIME_TAK_BUTTON = 'application/x-taktools-shelf-button'
MIME_TAK_TAB = 'application/x-taktools-shelf-tab'
WORKSPACE_CONTROL_NAME = 'takToolsWorkspaceControl'
LEGACY_WIN_NAME = 'takToolsWin'
LEGACY_DOCK_NAME = 'takTools'
OUTLINER_PANEL_NAME = 'takToolsOutlinerPanel'

SUBPROCESS_NO_WINDOW = 0x08000000


@dataclass
class Preferences:
    """User preferences persisted in data/preferences.ini."""

    outliner_percentage: int = 50
    common_tab_num_rows: int = 3
    default_task_tab: str = 'Rigging'
    icon_size: int = DEFAULT_ICON_SIZE
    num_icons_per_row: int = 10

    @classmethod
    def load(cls, file_path=PREFERENCES_FILE_PATH):
        """Load preferences from INI file with safe defaults."""
        prefs = cls()
        if not os.path.exists(file_path):
            return prefs

        parser = ConfigParser()
        try:
            parser.read(file_path, encoding='utf-8')
        except TypeError:
            parser.read(file_path)

        if parser.has_section('Panel'):
            prefs.outliner_percentage = parser.getint(
                'Panel', 'outlinerPercentage', fallback=prefs.outliner_percentage
            )
        if parser.has_section('Tab'):
            prefs.common_tab_num_rows = parser.getint(
                'Tab', 'commonTabNumRows', fallback=prefs.common_tab_num_rows
            )
            prefs.default_task_tab = parser.get(
                'Tab', 'defaultTaskTab', fallback=prefs.default_task_tab
            )
        if parser.has_section('Icon'):
            prefs.icon_size = parser.getint(
                'Icon', 'iconSize', fallback=prefs.icon_size
            )
            prefs.num_icons_per_row = parser.getint(
                'Icon', 'numIconsPerRow', fallback=prefs.num_icons_per_row
            )

        prefs.outliner_percentage = max(10, min(85, prefs.outliner_percentage))
        prefs.common_tab_num_rows = max(1, min(10, prefs.common_tab_num_rows))
        prefs.icon_size = max(16, min(96, prefs.icon_size))
        prefs.num_icons_per_row = max(3, min(30, prefs.num_icons_per_row))
        return prefs

    def save(self, file_path=PREFERENCES_FILE_PATH):
        """Save preferences back to INI file."""
        parent_dir = os.path.dirname(file_path)
        if parent_dir and not os.path.exists(parent_dir):
            os.makedirs(parent_dir)

        parser = ConfigParser()
        parser['Panel'] = {
            'outlinerPercentage': str(self.outliner_percentage),
        }
        parser['Tab'] = {
            'commonTabNumRows': str(self.common_tab_num_rows),
            'defaultTaskTab': str(self.default_task_tab),
        }
        parser['Icon'] = {
            'iconSize': str(self.icon_size),
            'numIconsPerRow': str(self.num_icons_per_row),
        }

        with open(file_path, 'w', encoding='utf-8') as fp:
            parser.write(fp)
