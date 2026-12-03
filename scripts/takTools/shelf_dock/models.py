"""Data models and JSON persistence store for Tak Tools shelves."""

from collections import OrderedDict
import copy
from dataclasses import dataclass, field
import json
import os
import tempfile

from .constants import COMMON_SHELF_ID, ICON_DEFAULT, SHELVES_DATA_PATH


@dataclass
class ToolItem:
    """Represents a single shelf tool button."""

    label: str = 'User_Script'
    annotation: str = ''
    image1: str = ICON_DEFAULT
    imageOverlayLabel: str = ''
    command: str = ''
    sourceType: str = 'python'
    noDefaultPopup: bool = True
    extra: dict = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data):
        """Create a ToolItem from a shelf JSON dict while preserving unknown keys."""
        known_keys = {
            'label',
            'annotation',
            'image1',
            'imageOverlayLabel',
            'command',
            'sourceType',
            'noDefaultPopup',
        }
        extra = {k: copy.deepcopy(v) for k, v in data.items() if k not in known_keys}
        source_type = (data.get('sourceType') or 'python').lower()
        if source_type not in ('python', 'mel'):
            source_type = 'python'
        return cls(
            label=data.get('label') or '',
            annotation=data.get('annotation') or '',
            image1=data.get('image1') or ICON_DEFAULT,
            imageOverlayLabel=data.get('imageOverlayLabel') or '',
            command=data.get('command') or '',
            sourceType=source_type,
            noDefaultPopup=bool(data.get('noDefaultPopup', True)),
            extra=extra,
        )

    def to_dict(self):
        """Serialize back to the legacy shelfButtonInfos JSON format."""
        out = OrderedDict()
        out['label'] = self.label
        out['annotation'] = self.annotation
        out['image1'] = self.image1
        out['imageOverlayLabel'] = self.imageOverlayLabel
        out['command'] = self.command
        out['sourceType'] = self.sourceType
        out['noDefaultPopup'] = self.noDefaultPopup
        for key, value in self.extra.items():
            if key not in out:
                out[key] = copy.deepcopy(value)
        return out

    def clone(self):
        """Return a deep copy of this ToolItem."""
        return ToolItem(
            label=self.label,
            annotation=self.annotation,
            image1=self.image1,
            imageOverlayLabel=self.imageOverlayLabel,
            command=self.command,
            sourceType=self.sourceType,
            noDefaultPopup=self.noDefaultPopup,
            extra=copy.deepcopy(self.extra),
        )


@dataclass
class ShelfSection:
    """Represents either the Common shelf or one Tab/Frame section."""

    shelf_id: str
    tab_name: str
    frame_name: str
    order: int = 0
    collapse: bool = False
    tools: list = field(default_factory=list)
    file_path: str = ''

    @property
    def is_common(self):
        return self.shelf_id == COMMON_SHELF_ID

    @property
    def display_location(self):
        if self.is_common:
            return COMMON_SHELF_ID
        return '{} > {}'.format(self.tab_name, self.frame_name)


def _atomic_write_json(file_path, payload):
    """Write JSON atomically to avoid corrupting shelf files on interruption."""
    parent_dir = os.path.dirname(file_path)
    if parent_dir and not os.path.exists(parent_dir):
        os.makedirs(parent_dir)

    fd, temp_path = tempfile.mkstemp(prefix='.tmp_shelf_', suffix='.json', dir=parent_dir)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as fp:
            json.dump(payload, fp, indent=4, ensure_ascii=False)
        os.replace(temp_path, file_path)
    except Exception:
        if os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except OSError:
                pass
        raise


def _sanitize_name(name):
    """Sanitize tab/frame names to remain valid filenames."""
    return (name or '').strip().replace('/', '-').replace('\\', '-')


class ShelfStore:
    """Manages loading, saving, mutating, and searching shelf sections."""

    def __init__(self, shelves_dir=SHELVES_DATA_PATH):
        self.shelves_dir = shelves_dir
        self.common_section = None
        self.task_sections = []
        self._backup_snapshot = None

    def load_all(self):
        """Load Common.json and all task shelf JSON files from shelves_dir."""
        self.common_section = None
        self.task_sections = []

        if not os.path.isdir(self.shelves_dir):
            os.makedirs(self.shelves_dir)

        common_path = os.path.join(self.shelves_dir, 'Common.json')
        if os.path.exists(common_path):
            with open(common_path, 'r', encoding='utf-8') as fp:
                data = json.load(fp, object_pairs_hook=OrderedDict)
            tools = [ToolItem.from_dict(item) for item in data.get('shelfButtonInfos', [])]
            self.common_section = ShelfSection(
                shelf_id=COMMON_SHELF_ID,
                tab_name=COMMON_SHELF_ID,
                frame_name=COMMON_SHELF_ID,
                order=0,
                collapse=False,
                tools=tools,
                file_path=common_path,
            )
        else:
            self.common_section = ShelfSection(
                shelf_id=COMMON_SHELF_ID,
                tab_name=COMMON_SHELF_ID,
                frame_name=COMMON_SHELF_ID,
                order=0,
                collapse=False,
                tools=[],
                file_path=common_path,
            )

        raw_tasks = []
        for entry in sorted(os.listdir(self.shelves_dir)):
            if not entry.lower().endswith('.json'):
                continue
            if entry == 'Common.json':
                continue
            file_path = os.path.join(self.shelves_dir, entry)
            if not os.path.isfile(file_path):
                continue

            with open(file_path, 'r', encoding='utf-8') as fp:
                data = json.load(fp, object_pairs_hook=OrderedDict)

            stem = os.path.splitext(entry)[0]
            if '_' in stem:
                fallback_tab, fallback_frame = stem.split('_', 1)
            else:
                fallback_tab, fallback_frame = stem, 'Default'

            tab_name = data.get('tabName') or fallback_tab
            frame_name = data.get('frameName') or fallback_frame
            order = int(data.get('order', 999))
            collapse = bool(data.get('collapse', False))
            tools = [ToolItem.from_dict(item) for item in data.get('shelfButtonInfos', [])]
            shelf_id = '{}_{}'.format(tab_name, frame_name)

            raw_tasks.append(
                ShelfSection(
                    shelf_id=shelf_id,
                    tab_name=tab_name,
                    frame_name=frame_name,
                    order=order,
                    collapse=collapse,
                    tools=tools,
                    file_path=file_path,
                )
            )

        raw_tasks.sort(key=lambda sec: (sec.order, sec.shelf_id))
        self.task_sections = raw_tasks

    def capture_backup(self):
        """Capture an in-memory snapshot of the current shelf state."""
        snapshot = []
        for sec in self.all_sections():
            snapshot.append({
                'shelf_id': sec.shelf_id,
                'tab_name': sec.tab_name,
                'frame_name': sec.frame_name,
                'order': sec.order,
                'collapse': sec.collapse,
                'file_path': sec.file_path,
                'tools': [t.to_dict() for t in sec.tools],
            })
        self._backup_snapshot = snapshot

    def restore_from_backup(self):
        """Restore shelf files and state from the captured session backup."""
        if self._backup_snapshot is None:
            self.load_all()
            return

        expected_paths = set()
        self.common_section = None
        self.task_sections = []

        for item in self._backup_snapshot:
            tools = [ToolItem.from_dict(d) for d in item['tools']]
            sec = ShelfSection(
                shelf_id=item['shelf_id'],
                tab_name=item['tab_name'],
                frame_name=item['frame_name'],
                order=item['order'],
                collapse=item['collapse'],
                tools=tools,
                file_path=item['file_path'],
            )
            expected_paths.add(os.path.normpath(sec.file_path))
            if sec.is_common:
                self.common_section = sec
            else:
                self.task_sections.append(sec)
            self.save_section(sec)

        # Remove JSON files created after backup
        if os.path.isdir(self.shelves_dir):
            for entry in os.listdir(self.shelves_dir):
                if entry.lower().endswith('.json'):
                    p = os.path.normpath(os.path.join(self.shelves_dir, entry))
                    if p not in expected_paths:
                        os.remove(p)

    def all_sections(self):
        """Return Common followed by all ordered task sections."""
        sections = []
        if self.common_section is not None:
            sections.append(self.common_section)
        sections.extend(self.task_sections)
        return sections

    def get_section(self, shelf_id):
        """Find a section by shelf_id."""
        for sec in self.all_sections():
            if sec.shelf_id == shelf_id:
                return sec
        return None

    def get_tab_names(self):
        """Return unique tab names in order of first appearance."""
        seen = OrderedDict()
        for sec in self.task_sections:
            seen[sec.tab_name] = True
        return list(seen.keys())

    def get_sections_for_tab(self, tab_name):
        """Return all sections belonging to tab_name in order."""
        return [sec for sec in self.task_sections if sec.tab_name == tab_name]

    def save_section(self, section):
        """Persist a single section to its JSON file."""
        if section.is_common:
            payload = OrderedDict()
            payload['shelfButtonInfos'] = [t.to_dict() for t in section.tools]
            file_path = section.file_path or os.path.join(self.shelves_dir, 'Common.json')
            section.file_path = file_path
            _atomic_write_json(file_path, payload)
            return

        payload = OrderedDict()
        payload['order'] = str(section.order).zfill(2)
        payload['tabName'] = section.tab_name
        payload['frameName'] = section.frame_name
        payload['collapse'] = bool(section.collapse)
        payload['shelfButtonInfos'] = [t.to_dict() for t in section.tools]
        file_path = section.file_path or os.path.join(
            self.shelves_dir, '{}_{}.json'.format(section.tab_name, section.frame_name)
        )
        section.file_path = file_path
        _atomic_write_json(file_path, payload)

    def save_all(self):
        """Normalize section orders and save every section to disk."""
        for idx, sec in enumerate(self.task_sections, start=1):
            sec.order = idx
        for sec in self.all_sections():
            self.save_section(sec)

    # ---- Tool CRUD ----
    def add_tool(self, section, tool, index=None, auto_save=True):
        """Insert a ToolItem into a section."""
        if index is None or index < 0 or index > len(section.tools):
            section.tools.append(tool)
            insert_idx = len(section.tools) - 1
        else:
            section.tools.insert(index, tool)
            insert_idx = index
        if auto_save:
            self.save_section(section)
        return insert_idx

    def update_tool(self, section, index, tool, auto_save=True):
        """Replace an existing ToolItem in a section."""
        if 0 <= index < len(section.tools):
            section.tools[index] = tool
            if auto_save:
                self.save_section(section)

    def remove_tool(self, section, index, auto_save=True):
        """Remove and return a ToolItem at index."""
        if 0 <= index < len(section.tools):
            removed = section.tools.pop(index)
            if auto_save:
                self.save_section(section)
            return removed
        return None

    def duplicate_tool(self, section, index, auto_save=True):
        """Duplicate a ToolItem right after index."""
        if not (0 <= index < len(section.tools)):
            return None
        cloned = section.tools[index].clone()
        cloned.label = '{} Copy'.format(cloned.label) if cloned.label else 'Copy'
        section.tools.insert(index + 1, cloned)
        if auto_save:
            self.save_section(section)
        return index + 1

    def move_tool(self, src_section, src_index, dst_section, dst_index=None, copy_mode=False, auto_save=True):
        """Move or copy a ToolItem within or across sections."""
        if not (0 <= src_index < len(src_section.tools)):
            return None

        if copy_mode:
            item = src_section.tools[src_index].clone()
            if dst_index is None or dst_index < 0 or dst_index > len(dst_section.tools):
                dst_section.tools.append(item)
                final_idx = len(dst_section.tools) - 1
            else:
                dst_section.tools.insert(dst_index, item)
                final_idx = dst_index
            if auto_save:
                self.save_section(dst_section)
            return final_idx

        if src_section is dst_section:
            item = src_section.tools.pop(src_index)
            if dst_index is None:
                dst_section.tools.append(item)
                final_idx = len(dst_section.tools) - 1
            else:
                target = dst_index
                if src_index < target:
                    target -= 1
                target = max(0, min(target, len(dst_section.tools)))
                dst_section.tools.insert(target, item)
                final_idx = target
            if auto_save:
                self.save_section(dst_section)
            return final_idx

        item = src_section.tools.pop(src_index)
        if dst_index is None or dst_index < 0 or dst_index > len(dst_section.tools):
            dst_section.tools.append(item)
            final_idx = len(dst_section.tools) - 1
        else:
            dst_section.tools.insert(dst_index, item)
            final_idx = dst_index

        if auto_save:
            self.save_section(src_section)
            self.save_section(dst_section)
        return final_idx

    # ---- Section & Tab CRUD ----
    def set_section_collapsed(self, section, collapsed, auto_save=True):
        """Update collapse state of a task section."""
        if section.is_common:
            return
        if section.collapse != bool(collapsed):
            section.collapse = bool(collapsed)
            if auto_save:
                self.save_section(section)

    def add_section(self, tab_name, frame_name, auto_save=True):
        """Create a new task section and persist its JSON file."""
        tab_name = _sanitize_name(tab_name)
        frame_name = _sanitize_name(frame_name)
        if not tab_name or not frame_name or tab_name == COMMON_SHELF_ID:
            raise ValueError('Invalid tab or frame name.')

        shelf_id = '{}_{}'.format(tab_name, frame_name)
        if self.get_section(shelf_id) is not None:
            raise ValueError('Section "{}" already exists.'.format(shelf_id))

        next_order = max((s.order for s in self.task_sections), default=0) + 1
        file_path = os.path.join(self.shelves_dir, '{}.json'.format(shelf_id))
        section = ShelfSection(
            shelf_id=shelf_id,
            tab_name=tab_name,
            frame_name=frame_name,
            order=next_order,
            collapse=False,
            tools=[],
            file_path=file_path,
        )
        self.task_sections.append(section)
        if auto_save:
            self.save_section(section)
        return section

    def delete_section(self, section, auto_save=True):
        """Delete a task section and remove its JSON file."""
        if section.is_common:
            raise ValueError('"Common" shelf cannot be deleted.')

        if section in self.task_sections:
            self.task_sections.remove(section)

        if section.file_path and os.path.exists(section.file_path):
            os.remove(section.file_path)

        if auto_save:
            self.save_all()

    def rename_section(self, section, new_tab_name, new_frame_name, auto_save=True):
        """Rename a task section's tab and/or frame and rename its JSON file."""
        if section.is_common:
            raise ValueError('"Common" shelf cannot be renamed.')

        new_tab = _sanitize_name(new_tab_name)
        new_frame = _sanitize_name(new_frame_name)
        if not new_tab or not new_frame or new_tab == COMMON_SHELF_ID:
            raise ValueError('Invalid tab or frame name.')

        new_id = '{}_{}'.format(new_tab, new_frame)
        existing = self.get_section(new_id)
        if existing is not None and existing is not section:
            raise ValueError('Section "{}" already exists.'.format(new_id))

        old_path = section.file_path
        new_path = os.path.join(self.shelves_dir, '{}.json'.format(new_id))

        section.tab_name = new_tab
        section.frame_name = new_frame
        section.shelf_id = new_id
        section.file_path = new_path

        if auto_save:
            self.save_section(section)
            if old_path and os.path.normpath(old_path) != os.path.normpath(new_path):
                if os.path.exists(old_path):
                    os.remove(old_path)

    def rename_tab(self, old_tab_name, new_tab_name, auto_save=True):
        """Rename all sections under old_tab_name to new_tab_name."""
        new_tab = _sanitize_name(new_tab_name)
        if not new_tab or new_tab == COMMON_SHELF_ID:
            raise ValueError('Invalid tab name.')
        if old_tab_name == new_tab:
            return

        targets = self.get_sections_for_tab(old_tab_name)
        for sec in targets:
            new_id = '{}_{}'.format(new_tab, sec.frame_name)
            existing = self.get_section(new_id)
            if existing is not None and existing.tab_name != old_tab_name:
                raise ValueError('Target section "{}" already exists.'.format(new_id))

        for sec in targets:
            self.rename_section(sec, new_tab, sec.frame_name, auto_save=auto_save)

    def move_section_in_tab(self, section, direction, auto_save=True):
        """Move a section up (-1) or down (+1) within its tab."""
        tab_sections = self.get_sections_for_tab(section.tab_name)
        if section not in tab_sections:
            return False
        local_idx = tab_sections.index(section)
        target_local_idx = local_idx + direction
        if not (0 <= target_local_idx < len(tab_sections)):
            return False

        other = tab_sections[target_local_idx]
        idx_a = self.task_sections.index(section)
        idx_b = self.task_sections.index(other)
        self.task_sections[idx_a], self.task_sections[idx_b] = (
            self.task_sections[idx_b],
            self.task_sections[idx_a],
        )
        if auto_save:
            self.save_all()
        return True

    def reorder_sections(self, ordered_sections, auto_save=True):
        """Apply an explicit ordering to task_sections."""
        self.task_sections = list(ordered_sections)
        if auto_save:
            self.save_all()

    def move_tab(self, tab_name, direction, auto_save=True):
        """Move an entire tab left (-1) or right (+1)."""
        tabs = self.get_tab_names()
        if tab_name not in tabs:
            return False
        idx = tabs.index(tab_name)
        target = idx + direction
        if not (0 <= target < len(tabs)):
            return False
        tabs[idx], tabs[target] = tabs[target], tabs[idx]

        reordered = []
        for t in tabs:
            reordered.extend(self.get_sections_for_tab(t))
        self.task_sections = reordered
        if auto_save:
            self.save_all()
        return True

    def move_tab_to_index(self, tab_name, dst_index, auto_save=True):
        """Move an entire tab to insertion index dst_index."""
        tabs = self.get_tab_names()
        if tab_name not in tabs:
            return False
        src_idx = tabs.index(tab_name)
        if dst_index == src_idx or dst_index == src_idx + 1:
            return False

        tabs.pop(src_idx)
        target = dst_index - 1 if src_idx < dst_index else dst_index
        target = max(0, min(target, len(tabs)))
        tabs.insert(target, tab_name)

        reordered = []
        for t in tabs:
            reordered.extend(self.get_sections_for_tab(t))
        self.task_sections = reordered
        if auto_save:
            self.save_all()
        return True

    # ---- Search ----
    def search(self, query, limit=100):
        """Search all tools across Common and Task sections ordered by relevance."""
        q = (query or '').strip().lower()
        if not q:
            return []

        results = []
        for sec in self.all_sections():
            for idx, tool in enumerate(sec.tools):
                label = (tool.label or '').lower()
                annotation = (tool.annotation or '').lower()
                command = (tool.command or '').lower()

                if q in label or q in annotation or q in command:
                    relevance = 0
                    if q == label:
                        relevance += 100
                    elif q in label:
                        relevance += 50
                    if label.startswith(q):
                        relevance += 30
                    if q in annotation:
                        relevance += 20
                    if q in command:
                        relevance += 10

                    results.append({
                        'section': sec,
                        'index': idx,
                        'tool': tool,
                        'relevance': relevance,
                    })

        results.sort(key=lambda r: r['relevance'], reverse=True)
        return results[:limit]
