"""
=====================================================================
    DeformerSaver - Tool for saving and loading skinWeights,
    geometries, and blendShapes in Maya

    (c) 2013 - 2016 by Thomas Bittner
    thomasbittner@hotmail.de
    Updated by LEE SANGTAK

    source the file and then run: showUI()

=====================================================================
"""

import os
import json
import re
import shutil
import struct
import tempfile
import difflib
import time

import maya.OpenMaya as OpenMaya
import maya.OpenMayaAnim as OpenMayaAnim
from maya import cmds, mel
import maya.OpenMayaUI as mui


MAYA_VERSION = int(cmds.about(version=True))
if MAYA_VERSION <= 2016:
    from PySide.QtGui import *
    from PySide.QtCore import *
    import shiboken
elif 2017 <= MAYA_VERSION <= 2024:
    from PySide2.QtWidgets import *
    from PySide2.QtGui import *
    from PySide2.QtCore import *
    import shiboken2 as shiboken
elif 2025 <= MAYA_VERSION:
    from PySide6.QtWidgets import *
    from PySide6.QtGui import *
    from PySide6.QtCore import *
    import shiboken6 as shiboken


EXT = '.sw'
OPTIONVAR_LAST_PATH = 'deformerSaver_lastFilePath'
LEGACY_OPTIONVAR_LAST_PATH = 'bSkinSaver_lastFilePath'

mainWin = None


def getMayaWindow():
    ptr = mui.MQtUtil.mainWindow()
    if ptr:
        return shiboken.wrapInstance(int(ptr), QWidget)
    return None


def getSelectedGeometries():
    selShapes = cmds.ls(sl=True, dag=True, ni=True, type=['mesh', 'nurbsCurve', 'nurbsSurface']) or []
    if not selShapes:
        return []
    return cmds.filterExpand(selShapes, sm=[9, 10, 12]) or []


def getLastFilePath():
    for key in (OPTIONVAR_LAST_PATH, LEGACY_OPTIONVAR_LAST_PATH):
        if cmds.optionVar(exists=key):
            val = str(cmds.optionVar(q=key) or '').strip()
            if val:
                return val
    return ''


def saveLastFilePath(filePath):
    if filePath:
        cmds.optionVar(sv=(OPTIONVAR_LAST_PATH, filePath.replace('\\', '/')))


def getDefaultSaveDir():
    lastPath = getLastFilePath()
    if lastPath:
        lastDir = os.path.dirname(lastPath)
        if os.path.isdir(lastDir):
            return lastDir
    return os.path.join(os.path.expanduser("~"), "Downloads").replace('\\', '/')


def showUI(initialTab=0, loadFile=None):
    global mainWin
    if mainWin is not None:
        try:
            mainWin.close()
            mainWin.deleteLater()
        except Exception:
            pass
        mainWin = None

    mainWin = DeformerSaverUI(initialTab=initialTab, loadFile=loadFile)
    mainWin.show()
    mainWin.raise_()
    mainWin.activateWindow()
    return mainWin


def showSkinRemapDialog(swFilePath, namespace='', geoCheck=False, parent=None, initialTab=0, showAllGeos=False):
    """Backward-compatible wrapper that opens the unified DeformerSaver Load tab."""
    win = showUI(initialTab=1, loadFile=swFilePath)
    if win and initialTab in (0, 1):
        win.remapTabWidget.setCurrentIndex(initialTab)
    if win and geoCheck:
        if win.loadGeoCheck.isEnabled():
            win.loadGeoCheck.setChecked(True)
        if win.loadBlendShapeCheck.isEnabled():
            win.loadBlendShapeCheck.setChecked(True)
    return win


# ---------------------------------------------------------------------
# File / Scene Query & Matching Utilities
# ---------------------------------------------------------------------

def getDeformerBasePath(inputFile):
    """Return normalized base path without extension (supports .sw, .abc, and *_blendShapes/manifest.json)."""
    nicePath = inputFile.replace('\\', '/').rstrip('/')
    if os.path.basename(nicePath) == 'manifest.json':
        parentDir = os.path.dirname(nicePath)
        if parentDir.endswith('_blendShapes'):
            return parentDir[:-len('_blendShapes')]
    basePath, _ = os.path.splitext(nicePath)
    return basePath


def getSwFilePath(inputFile):
    """Return the corresponding .sw file path for the given input path."""
    return "{}{}".format(getDeformerBasePath(inputFile), EXT)


def getAbcFilePath(inputFile):
    """Return the corresponding .abc file path for the given .sw file path."""
    return "{}.abc".format(getDeformerBasePath(inputFile))


def getBlendShapeDir(inputFile):
    """Return the blendShapes export/import directory path for the given .sw file path."""
    return "{}_blendShapes".format(getDeformerBasePath(inputFile))


def parseSwFileJoints(inputFile):
    """
    Parse a .sw file and return:
    - objects: list of object names
    - objectJoints: dict of {objectName: [joint1, joint2, ...]}
    - uniqueJoints: list of unique joint names in order of appearance
    """
    if not inputFile or not os.path.isfile(inputFile):
        return [], {}, []

    with open(inputFile, 'r') as f:
        content = f.read()

    if not content:
        return [], {}, []

    content = content.replace('\r\n', '\n').replace('\r', '\n')

    objects = []
    objectJoints = {}
    uniqueJoints = []
    seen = set()

    sep = '\n============'
    pos = 0
    n = len(content)

    while pos < n:
        while pos < n and content[pos] in ' \t\n':
            pos += 1
        if pos >= n:
            break

        sepIdx = content.find(sep, pos)
        if sepIdx == -1:
            headerText = content[pos:]
            nextPos = n
        else:
            headerText = content[pos:sepIdx]
            lineEnd = content.find('\n', sepIdx + 1)
            if lineEnd == -1:
                nextPos = n
            else:
                blankIdx = content.find('\n\n', lineEnd)
                nextPos = (blankIdx + 2) if blankIdx != -1 else n

        headerLines = [ln.strip() for ln in headerText.split('\n') if ln.strip()]
        if headerLines:
            objName = headerLines[0]
            if objName not in objectJoints:
                objects.append(objName)
                objectJoints[objName] = []
            for jnt in headerLines[1:]:
                objectJoints[objName].append(jnt)
                if jnt not in seen:
                    seen.add(jnt)
                    uniqueJoints.append(jnt)

        pos = nextPos

    return objects, objectJoints, uniqueJoints


def getManifestGeometries(inputFile):
    """Return unique geometry names referenced in <base>_blendShapes/manifest.json."""
    if not inputFile:
        return []
    manifestPath = os.path.join(getBlendShapeDir(inputFile), 'manifest.json')
    if not os.path.isfile(manifestPath):
        return []

    try:
        with open(manifestPath, 'r') as f:
            data = json.load(f)
    except Exception:
        return []

    geos = []
    seen = set()
    for entry in data.get('blendShapes', []):
        for g in entry.get('geometries', []):
            if g and g not in seen:
                seen.add(g)
                geos.append(g)
    return geos


def getSceneGeometryNames():
    """Return sorted unique short names of all geometry transforms in the Maya scene."""
    shapes = cmds.ls(dag=True, ni=True, type=['mesh', 'nurbsCurve', 'nurbsSurface']) or []
    if not shapes:
        return []
    transforms = cmds.listRelatives(shapes, p=True, fullPath=False) or []
    seen = set()
    result = []
    for t in transforms:
        short = t.split('|')[-1]
        if short not in seen:
            seen.add(short)
            result.append(short)
    return sorted(result, key=lambda x: (x.lower(), x))


def getSceneJointNames():
    """Return sorted unique short names of all joints in the Maya scene."""
    joints = cmds.ls(type='joint') or []
    seen = set()
    result = []
    for j in joints:
        short = j.split('|')[-1]
        if short not in seen:
            seen.add(short)
            result.append(short)
    return sorted(result, key=lambda x: (x.lower(), x))


def _stripNamespace(name):
    return name.split(':')[-1] if name else ''


def _buildSceneNameLookup(sceneNames):
    """Build exact and namespace-stripped lookup sets/maps for scene objects."""
    exactSet = set(sceneNames)
    noNsMap = {}
    for sn in sceneNames:
        key = _stripNamespace(sn).lower()
        if key not in noNsMap:
            noNsMap[key] = sn
    return exactSet, noNsMap


def checkMissingGeometries(fileGeos, namespace=''):
    """Check which geometries in fileGeos do not exist in the Maya scene."""
    sceneGeos = getSceneGeometryNames()
    sceneSet, noNsMap = _buildSceneNameLookup(sceneGeos)
    missing = []
    existing = []

    for fg in fileGeos:
        target = (namespace + fg) if namespace and not fg.startswith(namespace) else fg
        if target in sceneSet or fg in sceneSet or _stripNamespace(fg).lower() in noNsMap or cmds.objExists(target):
            existing.append(fg)
        else:
            missing.append(fg)

    return missing, existing


def checkMissingJoints(fileJoints, namespace=''):
    """Check which joints in fileJoints do not exist in the Maya scene."""
    sceneJoints = getSceneJointNames()
    sceneSet, noNsMap = _buildSceneNameLookup(sceneJoints)
    missing = []
    existing = []

    for fj in fileJoints:
        target = (namespace + fj) if namespace and not fj.startswith(namespace) else fj
        if target in sceneSet or fj in sceneSet or _stripNamespace(fj).lower() in noNsMap or cmds.objExists(target):
            existing.append(fj)
        else:
            missing.append(fj)

    return missing, existing


def _autoMatchName(fileName, sceneNames, normalizer):
    """Find best match for fileName in sceneNames (exact, namespace-stripped, normalized, fuzzy)."""
    if not sceneNames or not fileName:
        return None

    fileLower = fileName.lower()
    for sn in sceneNames:
        if sn.lower() == fileLower:
            return sn

    fileNoNs = _stripNamespace(fileName).lower()
    for sn in sceneNames:
        if _stripNamespace(sn).lower() == fileNoNs:
            return sn

    normFile = normalizer(fileNoNs)
    for sn in sceneNames:
        if normalizer(_stripNamespace(sn).lower()) == normFile:
            return sn

    matches = difflib.get_close_matches(fileName, sceneNames, n=1, cutoff=0.55)
    if matches:
        return matches[0]

    strippedScene = [_stripNamespace(sn) for sn in sceneNames]
    matchesNoNs = difflib.get_close_matches(_stripNamespace(fileName), strippedScene, n=1, cutoff=0.55)
    if matchesNoNs:
        idx = strippedScene.index(matchesNoNs[0])
        return sceneNames[idx]

    return None


def autoMatchGeometry(fileGeo, sceneGeos):
    """Try to find the best match for fileGeo in sceneGeos."""
    def normalizeGeo(n):
        for s in ['_geo', '_mesh', '_ply', '_shape', '_geom', '_grp']:
            if n.endswith(s):
                n = n[:-len(s)]
        return n

    return _autoMatchName(fileGeo, sceneGeos, normalizeGeo)


def autoMatchJoint(fileJoint, sceneJoints):
    """Try to find the best match for fileJoint in sceneJoints."""
    def normalizeJoint(n):
        if n.startswith('left_') or n.startswith('l_'):
            n = 'l_' + n.split('_', 1)[-1]
        elif n.startswith('right_') or n.startswith('r_'):
            n = 'r_' + n.split('_', 1)[-1]
        for s in ['_jnt', '_joint', '_bind', '_skn', '_drv', '_bn']:
            if n.endswith(s):
                n = n[:-len(s)]
        return n

    return _autoMatchName(fileJoint, sceneJoints, normalizeJoint)


def updateSwFileWithMapping(inputFile, jointMapping=None, geoMapping=None, backup=True):
    """
    Update geometry and joint names in .sw file according to:
    - geoMapping {oldGeoName: newGeoName}
    - jointMapping {oldJointName: newJointName}
    Optionally create a .bak backup.
    """
    if not os.path.isfile(inputFile):
        cmds.warning("File does not exist: {}".format(inputFile))
        return False

    if backup:
        bakFile = inputFile + '.bak'
        try:
            shutil.copy2(inputFile, bakFile)
        except Exception as e:
            cmds.warning("Failed to create backup: {}".format(e))

    with open(inputFile, 'r') as f:
        lines = f.readlines()

    newLines = []
    filePosition = 0
    modifiedJointCount = 0
    modifiedGeoCount = 0

    for line in lines:
        stripped = line.strip()
        if not stripped:
            if filePosition == 2:
                filePosition = 0
            newLines.append(line)
            continue

        if filePosition == 0:
            filePosition = 1
            if geoMapping and stripped in geoMapping and geoMapping[stripped]:
                newGeo = geoMapping[stripped]
                ending = '\n' if line.endswith('\n') else ''
                newLines.append(newGeo + ending)
                if newGeo != stripped:
                    modifiedGeoCount += 1
            else:
                newLines.append(line)

        elif filePosition == 1:
            if stripped.startswith("============"):
                filePosition = 2
                newLines.append(line)
            else:
                if jointMapping and stripped in jointMapping and jointMapping[stripped]:
                    newJoint = jointMapping[stripped]
                    ending = '\n' if line.endswith('\n') else ''
                    newLines.append(newJoint + ending)
                    if newJoint != stripped:
                        modifiedJointCount += 1
                else:
                    newLines.append(line)

        elif filePosition == 2:
            newLines.append(line)

    with open(inputFile, 'w') as f:
        f.writelines(newLines)

    print("Updated {} geometry names and {} joint names in {}".format(
        modifiedGeoCount, modifiedJointCount, inputFile
    ))
    return True


# ---------------------------------------------------------------------
# BlendShape Export / Import Helpers
# ---------------------------------------------------------------------

def _getBlendShapeTransformLongPaths(bsNode):
    """Return ordered unique long transform paths deformed by a blendShape node."""
    bsShapes = cmds.blendShape(bsNode, q=True, geometry=True) or []
    result = []
    seen = set()
    for shape in bsShapes:
        parents = cmds.listRelatives(shape, parent=True, fullPath=True) or []
        if not parents:
            continue
        parentLong = parents[0]
        if parentLong not in seen:
            seen.add(parentLong)
            result.append(parentLong)
    return result


def getGeometryBlendShapes(geoList):
    """Return [(bsNode, [geoShortName, ...]), ...] in evaluation order for geoList."""
    result = []
    seenNodes = set()
    for geo in geoList or []:
        geoLongList = cmds.ls(geo, long=True) or []
        if not geoLongList:
            continue
        geoLong = geoLongList[0]
        shapes = cmds.listRelatives(geoLong, shapes=True, noIntermediate=True, fullPath=True) or []
        if not shapes:
            continue
        hist = cmds.listHistory(shapes, pruneDagObjects=True, interestLevel=1) or []
        for node in reversed(hist):
            if cmds.nodeType(node) != 'blendShape' or node in seenNodes:
                continue
            bsParents = _getBlendShapeTransformLongPaths(node)
            if geoLong not in bsParents:
                continue
            seenNodes.add(node)
            geoShortNames = [_stripNamespace(p.split('|')[-1]) for p in bsParents]
            result.append((node, geoShortNames))
    return result


def _readSparseWeights(attrPath):
    """Read non-default (not 1.0) painted weights from a multi-index weight plug."""
    indices = cmds.getAttr(attrPath, multiIndices=True) or []
    if not indices:
        return {}

    vals = cmds.getAttr('{}[*]'.format(attrPath))
    if isinstance(vals, (list, tuple)) and len(vals) == len(indices):
        pairs = zip(indices, vals)
    else:
        pairs = [(idx, cmds.getAttr('{}[{}]'.format(attrPath, idx))) for idx in indices]

    sparse = {}
    for idx, val in pairs:
        fval = float(val)
        if abs(fval - 1.0) > 1e-6:
            sparse[str(idx)] = round(fval, 6)
    return sparse


def _collectBlendShapePaintedWeights(bsNode):
    """Collect painted baseWeights and targetWeights for all target geometries on bsNode."""
    baseWeights = {}
    targetWeights = {}
    geoIndices = cmds.getAttr('{}.inputTarget'.format(bsNode), multiIndices=True) or []

    for geoIdx in geoIndices:
        baseSparse = _readSparseWeights('{}.inputTarget[{}].baseWeights'.format(bsNode, geoIdx))
        if baseSparse:
            baseWeights[str(geoIdx)] = baseSparse

        tgIndices = cmds.getAttr('{}.inputTarget[{}].inputTargetGroup'.format(bsNode, geoIdx), multiIndices=True) or []
        geoTargetMap = {}
        for tgIdx in tgIndices:
            tgSparse = _readSparseWeights(
                '{}.inputTarget[{}].inputTargetGroup[{}].targetWeights'.format(bsNode, geoIdx, tgIdx)
            )
            if tgSparse:
                geoTargetMap[str(tgIdx)] = tgSparse
        if geoTargetMap:
            targetWeights[str(geoIdx)] = geoTargetMap

    return baseWeights, targetWeights


def _applyBlendShapePaintedWeights(bsNode, baseWeights, targetWeights):
    """Restore painted baseWeights and targetWeights onto bsNode."""
    for geoIdx, wmap in (baseWeights or {}).items():
        for vtxIdx, val in wmap.items():
            cmds.setAttr('{}.inputTarget[{}].baseWeights[{}]'.format(bsNode, geoIdx, vtxIdx), float(val))

    for geoIdx, tgMap in (targetWeights or {}).items():
        for tgIdx, wmap in tgMap.items():
            for vtxIdx, val in wmap.items():
                cmds.setAttr(
                    '{}.inputTarget[{}].inputTargetGroup[{}].targetWeights[{}]'.format(bsNode, geoIdx, tgIdx, vtxIdx),
                    float(val)
                )


def _packShpString(text):
    """Pack a string in Maya .shp length-prefixed UTF-8 null-terminated format."""
    encoded = text.encode('utf-8') + b'\x00'
    return struct.pack('<I', len(encoded)) + encoded


def _createPatchedShpFile(srcShpPath, geoReplacements):
    """Create a temporary .shp copy with remapped base shape/transform names, or None if unchanged."""
    needed = [r for r in geoReplacements if r[0] != r[2] or r[1] != r[3]]
    if not needed:
        return None

    with open(srcShpPath, 'rb') as f:
        data = f.read()

    for oldShape, oldTransform, newShape, newTransform in needed:
        oldPair = _packShpString(oldShape) + _packShpString(oldTransform)
        newPair = _packShpString(newShape) + _packShpString(newTransform)
        if oldPair in data:
            data = data.replace(oldPair, newPair, 1)
        else:
            if oldShape != newShape:
                data = data.replace(_packShpString(oldShape), _packShpString(newShape), 1)
            if oldTransform != newTransform:
                data = data.replace(_packShpString(oldTransform), _packShpString(newTransform), 1)

    fd, tmpPath = tempfile.mkstemp(suffix='.shp')
    try:
        os.write(fd, data)
    finally:
        os.close(fd)
    return tmpPath.replace('\\', '/')


def _getBlendShapeSourceNames(bsNode):
    """Return (sourceGeometries, sourceShapes) matching the names written into Maya .shp."""
    bsShapes = cmds.blendShape(bsNode, q=True, geometry=True) or []
    srcGeos = []
    srcShapes = []
    seenParents = set()
    for shape in bsShapes:
        parents = cmds.listRelatives(shape, parent=True, fullPath=True) or []
        if not parents:
            continue
        parentLong = parents[0]
        if parentLong in seenParents:
            continue
        seenParents.add(parentLong)
        srcGeos.append(parentLong.split('|')[-1])
        srcShapes.append(shape.split('|')[-1])
    return srcGeos, srcShapes


def bSaveBlendShapes(inputFile, selGeos, envelopeOverrides=None):
    """Export all blendShape nodes affecting selGeos into <base>_blendShapes/ with manifest.json."""
    bsDir = getBlendShapeDir(inputFile)
    bsList = getGeometryBlendShapes(selGeos)

    if os.path.isdir(bsDir):
        shutil.rmtree(bsDir)

    if not bsList:
        return []

    os.makedirs(bsDir)
    manifestEntries = []

    for idx, (bsNode, geoShortNames) in enumerate(bsList):
        bsShortName = _stripNamespace(bsNode.split('|')[-1])
        safeName = re.sub(r'[^A-Za-z0-9_.-]+', '_', bsShortName)
        shpFileName = '{:02d}_{}.shp'.format(idx, safeName)
        shpPath = os.path.join(bsDir, shpFileName).replace('\\', '/')

        cmds.blendShape(bsNode, edit=True, export=shpPath)

        if cmds.attributeQuery('deformationOrder', node=bsNode, exists=True):
            deformOrder = int(cmds.getAttr('{}.deformationOrder'.format(bsNode)))
        else:
            deformOrder = 0

        originVal = cmds.getAttr('{}.origin'.format(bsNode))
        originStr = 'world' if originVal == 0 else 'local'

        if envelopeOverrides and bsNode in envelopeOverrides:
            envelope = float(envelopeOverrides[bsNode])
        else:
            envelope = float(cmds.getAttr('{}.envelope'.format(bsNode)))

        baseWeights, targetWeights = _collectBlendShapePaintedWeights(bsNode)
        srcGeos, srcShapes = _getBlendShapeSourceNames(bsNode)

        manifestEntries.append({
            'name': bsShortName,
            'geometries': geoShortNames,
            'sourceGeometries': srcGeos,
            'sourceShapes': srcShapes,
            'deformationOrder': deformOrder,
            'origin': originStr,
            'envelope': envelope,
            'file': shpFileName,
            'baseWeights': baseWeights,
            'targetWeights': targetWeights,
        })

    manifestPath = os.path.join(bsDir, 'manifest.json')
    with open(manifestPath, 'w') as f:
        json.dump({'version': 1, 'blendShapes': manifestEntries}, f, indent=2)

    print('Saved {} blendShape(s) to {}'.format(len(manifestEntries), bsDir))
    return manifestEntries


def bLoadBlendShapes(inputFile, namespace='', geoMapping=None, targetGeos=None):
    """Import blendShape nodes from <base>_blendShapes/manifest.json onto scene geometries."""
    bsDir = getBlendShapeDir(inputFile)
    manifestPath = os.path.join(bsDir, 'manifest.json')
    if not os.path.isfile(manifestPath):
        return []

    with open(manifestPath, 'r') as f:
        data = json.load(f)

    entries = data.get('blendShapes', [])
    if not entries:
        return []

    targetGeoSet = set(targetGeos) if targetGeos is not None else None

    # Preserve original evaluation order:
    # - pre-deformation (0) uses frontOfChain=True which prepends, so apply in reverse order.
    # - post-deformation (1) uses before=True and other/after (2) uses after=True, both append sequentially.
    preEntries = [e for e in entries if e.get('deformationOrder', 0) == 0]
    postEntries = [e for e in entries if e.get('deformationOrder', 0) == 1]
    afterEntries = [e for e in entries if e.get('deformationOrder', 0) not in (0, 1)]
    orderedEntries = list(reversed(preEntries)) + postEntries + afterEntries

    importedNodes = []
    for entry in orderedEntries:
        shpFile = entry.get('file', '')
        shpPath = os.path.join(bsDir, shpFile).replace('\\', '/')
        if not shpFile or not os.path.isfile(shpPath):
            cmds.warning('BlendShape .shp file not found: {}'.format(shpPath))
            continue

        rawGeos = entry.get('geometries', [])
        if targetGeoSet is not None and not any(g in targetGeoSet for g in rawGeos):
            continue

        srcGeos = entry.get('sourceGeometries', rawGeos)
        srcShapes = entry.get('sourceShapes', [])

        resolvedGeos = []
        resolvedPairs = []
        seenGeos = set()
        for idx, rawGeo in enumerate(rawGeos):
            if targetGeoSet is not None and rawGeo not in targetGeoSet:
                continue

            if geoMapping and rawGeo in geoMapping and geoMapping[rawGeo]:
                mappedGeo = geoMapping[rawGeo]
            else:
                mappedGeo = rawGeo

            targetGeo = (namespace + mappedGeo) if (namespace and not mappedGeo.startswith(namespace)) else mappedGeo
            chosen = None
            if cmds.objExists(targetGeo):
                chosen = targetGeo
            elif cmds.objExists(mappedGeo):
                chosen = mappedGeo

            if chosen and chosen not in seenGeos:
                seenGeos.add(chosen)
                resolvedGeos.append(chosen)
                oldTransform = srcGeos[idx] if idx < len(srcGeos) else rawGeo
                oldShape = srcShapes[idx] if idx < len(srcShapes) else (oldTransform + 'Shape')
                resolvedPairs.append((chosen, oldShape, oldTransform))

        if not resolvedGeos:
            cmds.warning('Target geometry not found for blendShape "{}": {}'.format(
                entry.get('name', ''), rawGeos
            ))
            continue

        rawBsName = entry.get('name', 'blendShape')
        targetNs = namespace
        if not targetNs and ':' in resolvedGeos[0]:
            targetNs = resolvedGeos[0].rsplit(':', 1)[0] + ':'
        bsName = (targetNs + rawBsName) if (targetNs and not rawBsName.startswith(targetNs)) else rawBsName

        # Remove existing blendShape with the same name on the target geometry to avoid duplicate nodes on reload
        existingBsList = getGeometryBlendShapes([resolvedGeos[0]])
        for existingBs, _ in existingBsList:
            if existingBs.split('|')[-1] == bsName:
                cmds.delete(existingBs)

        deformOrder = int(entry.get('deformationOrder', 0))
        kwargs = {
            'name': bsName,
            'origin': entry.get('origin', 'local'),
        }
        if deformOrder == 0:
            kwargs['frontOfChain'] = True
        elif deformOrder == 1:
            kwargs['before'] = True
        else:
            kwargs['after'] = True

        bsNode = cmds.blendShape(resolvedGeos[0], **kwargs)[0]
        for extraGeo in resolvedGeos[1:]:
            cmds.blendShape(bsNode, edit=True, geometry=extraGeo)

        if cmds.attributeQuery('deformationOrder', node=bsNode, exists=True):
            currOrder = int(cmds.getAttr('{}.deformationOrder'.format(bsNode)))
            if currOrder != deformOrder:
                cmds.setAttr('{}.deformationOrder'.format(bsNode), deformOrder)

        # Match .shp embedded base shape/transform names when namespace or geoMapping changed them
        newSrcGeos, newSrcShapes = _getBlendShapeSourceNames(bsNode)
        geoReplacements = []
        for idx, (chosen, oldShape, oldTransform) in enumerate(resolvedPairs):
            newTransform = newSrcGeos[idx] if idx < len(newSrcGeos) else chosen.split('|')[-1]
            newShape = newSrcShapes[idx] if idx < len(newSrcShapes) else (newTransform + 'Shape')
            geoReplacements.append((oldShape, oldTransform, newShape, newTransform))

        patchedShp = _createPatchedShpFile(shpPath, geoReplacements)
        importPath = patchedShp if patchedShp else shpPath
        try:
            cmds.blendShape(bsNode, edit=True, ip=importPath, sd=True)
        finally:
            if patchedShp and os.path.isfile(patchedShp):
                os.remove(patchedShp)

        _applyBlendShapePaintedWeights(bsNode, entry.get('baseWeights'), entry.get('targetWeights'))

        if 'envelope' in entry and cmds.getAttr('{}.envelope'.format(bsNode), settable=True):
            cmds.setAttr('{}.envelope'.format(bsNode), float(entry['envelope']))

        importedNodes.append(bsNode)

    print('Loaded {} blendShape(s) from {}'.format(len(importedNodes), bsDir))
    return importedNodes


# ---------------------------------------------------------------------
# Core Skin Save / Load Functions
# ---------------------------------------------------------------------

def bFindSkinCluster(objectName):
    skinClst = mel.eval('findRelatedSkinCluster("{}");'.format(objectName))
    if skinClst:
        sels = OpenMaya.MSelectionList()
        sels.add(skinClst)
        skinObj = OpenMaya.MObject()
        sels.getDependNode(0, skinObj)
        return skinObj
    return False


def bSaveSkinValues(inputFile, geometry=False, blendShapes=None, skinWeights=True):
    """Save skin weights (.sw), and optionally geometry (.abc) and blendShapes (.shp)."""
    selGeos = getSelectedGeometries()
    if not selGeos:
        cmds.warning('no geometries selected')
        return False

    if blendShapes is None:
        blendShapes = bool(geometry)

    if not (skinWeights or geometry or blendShapes):
        cmds.warning('no export option selected')
        return False

    timeBefore = time.time()

    nicePath = inputFile.replace('\\', '/')
    outDir = os.path.dirname(nicePath)
    if outDir and not os.path.isdir(outDir):
        os.makedirs(outDir)

    bsList = getGeometryBlendShapes(selGeos) if (geometry or blendShapes) else []
    savedEnvelopes = {}
    for bsNode, _ in bsList:
        savedEnvelopes[bsNode] = float(cmds.getAttr('{}.envelope'.format(bsNode)))

    if geometry:
        if not cmds.pluginInfo('AbcExport', q=True, loaded=True):
            cmds.loadPlugin('AbcExport', quiet=True)

        abcFilePath = getAbcFilePath(inputFile)
        rootFlags = ''.join(' -root {0}'.format(selGeo) for selGeo in selGeos)

        try:
            for bsNode in savedEnvelopes:
                if cmds.getAttr('{}.envelope'.format(bsNode), settable=True):
                    cmds.setAttr('{}.envelope'.format(bsNode), 0.0)
            mel.eval(
                'AbcExport -j "-frameRange 0 0 -stripNamespaces -uvWrite -worldSpace -writeUVSets -dataFormat ogawa {0} -file {1}";'.format(
                    rootFlags, abcFilePath
                )
            )
        finally:
            for bsNode, envVal in savedEnvelopes.items():
                if cmds.objExists(bsNode) and cmds.getAttr('{}.envelope'.format(bsNode), settable=True):
                    cmds.setAttr('{}.envelope'.format(bsNode), envVal)

    if blendShapes:
        bSaveBlendShapes(inputFile, selGeos, envelopeOverrides=savedEnvelopes)

    if skinWeights:
        swFilePath = getSwFilePath(inputFile)
        with open(swFilePath, 'w') as output:
            cmds.select(selGeos, r=True)
            selection = OpenMaya.MSelectionList()
            OpenMaya.MGlobal.getActiveSelectionList(selection)
            iterate = OpenMaya.MItSelectionList(selection)

            while not iterate.isDone():
                node = OpenMaya.MDagPath()
                component = OpenMaya.MObject()
                iterate.getDagPath(node, component)
                objectName = OpenMaya.MFnDagNode(node).name()

                newTransform = OpenMaya.MFnTransform(node)
                for childIndex in range(newTransform.childCount()):
                    childObject = newTransform.child(childIndex)
                    if childObject.hasFn(OpenMaya.MFn.kMesh) or childObject.hasFn(OpenMaya.MFn.kNurbsSurface) or childObject.hasFn(OpenMaya.MFn.kCurve):
                        fnChildDag = OpenMaya.MFnDagNode(childObject)
                        if fnChildDag.isIntermediateObject():
                            continue
                        skinCluster = bFindSkinCluster(fnChildDag.partialPathName())
                        if skinCluster is not False:
                            bSkinPath = OpenMaya.MDagPath()
                            fnSkinCluster = OpenMayaAnim.MFnSkinCluster(skinCluster)
                            fnSkinCluster.getPathAtIndex(0, bSkinPath)
                            if OpenMaya.MFnDagNode(bSkinPath).isIntermediateObject():
                                fnChildDag.getPath(bSkinPath)

                            influenceArray = OpenMaya.MDagPathArray()
                            fnSkinCluster.influenceObjects(influenceArray)
                            influentsCount = influenceArray.length()
                            output.write(objectName + '\n')

                            for k in range(influentsCount):
                                jointTokens = str(influenceArray[k].fullPathName()).split('|')
                                jointName = _stripNamespace(jointTokens[-1])
                                output.write(jointName + '\n')

                            output.write('============\n')

                            fnVtxComp = OpenMaya.MFnSingleIndexedComponent()
                            vtxComponents = fnVtxComp.create(OpenMaya.MFn.kMeshVertComponent)

                            vertexCount = OpenMaya.MItGeometry(bSkinPath).count()
                            for i in range(vertexCount):
                                fnVtxComp.addElement(i)

                            WeightArray = OpenMaya.MFloatArray()
                            scriptUtil = OpenMaya.MScriptUtil()
                            infCountPtr = scriptUtil.asUintPtr()
                            fnSkinCluster.getWeights(bSkinPath, vtxComponents, WeightArray, infCountPtr)
                            infCount = OpenMaya.MScriptUtil.getUint(infCountPtr)

                            for i in range(vertexCount):
                                saveString = ' '.join(
                                    ['0' if x == 0 else str(x) for x in WeightArray[i * infCount:(i + 1) * infCount]]
                                )
                                output.write(saveString + '\n')

                            output.write('\n')

                iterate.next()

    print('done saving weights, it took ', (time.time() - timeBefore), ' seconds.')
    return True


def bSkinObject(objectName, fileJoints, weights):
    """Apply saved skin weights to objectName, preserving existing skinCluster via addInfluence."""
    if not cmds.objExists(objectName):
        print(objectName, " doesn't exist - skipping. ")
        return

    allSceneJoints = cmds.ls(type='joint') or []
    sceneJointShortSet = set(j.split('|')[-1] for j in allSceneJoints)
    missingInfs = [fj for fj in fileJoints if fj not in sceneJointShortSet and not cmds.objExists(fj)]
    if missingInfs:
        for mj in missingInfs:
            print('missing influence: ', mj)
        print(objectName, " can't be skinned because of missing influences.")
        return

    if cmds.nodeType(objectName) in ('mesh', 'nurbsSurface', 'nurbsCurve'):
        shape = objectName
    else:
        shapes = cmds.listRelatives(objectName, s=True, ni=True, fullPath=True) or []
        if not shapes:
            cmds.warning("No non-intermediate shape found for '{}' - skipping.".format(objectName))
            return
        shape = shapes[0]

    shapeSel = OpenMaya.MSelectionList()
    shapeSel.add(shape)
    shapeDagPath = OpenMaya.MDagPath()
    shapeSel.getDagPath(0, shapeDagPath)
    sceneVertCount = OpenMaya.MItGeometry(shapeDagPath).count()
    if sceneVertCount != len(weights):
        cmds.warning(
            "Vertex count mismatch on '{}': scene has {}, file has {} - skipping.".format(
                objectName, sceneVertCount, len(weights)
            )
        )
        return

    fileJointsMapArray = list(range(len(fileJoints)))
    objectEmptyJoints = []

    shapeVisState = cmds.getAttr('{}.visibility'.format(shape))
    cmds.setAttr('{}.visibility'.format(shape), True)

    try:
        skinCluster = bFindSkinCluster(objectName)
        if type(skinCluster) != type(True):
            skinClusterName = OpenMaya.MFnDependencyNode(skinCluster).name()
            fnSkinCluster = OpenMayaAnim.MFnSkinCluster(skinCluster)
            influentsArray = OpenMaya.MDagPathArray()
            infCount = fnSkinCluster.influenceObjects(influentsArray)
            influenceStringArray = [OpenMaya.MFnDagNode(influentsArray[i]).name() for i in range(infCount)]

            missingFromSC = [j for j in fileJoints if j not in influenceStringArray]
            if missingFromSC:
                for mj in missingFromSC:
                    cmds.skinCluster(skinClusterName, edit=True, addInfluence=mj, weight=0.0)
                influentsArray = OpenMaya.MDagPathArray()
                infCount = fnSkinCluster.influenceObjects(influentsArray)
                influenceStringArray = [OpenMaya.MFnDagNode(influentsArray[i]).name() for i in range(infCount)]

            objectFoundJointsInFile = [False] * len(influenceStringArray)
            for i, fj in enumerate(fileJoints):
                for k, sj in enumerate(influenceStringArray):
                    if fj == sj:
                        fileJointsMapArray[i] = k
                        objectFoundJointsInFile[k] = True
                        break

            for i, found in enumerate(objectFoundJointsInFile):
                if not found:
                    objectEmptyJoints.append(i)
        else:
            scList = cmds.skinCluster(fileJoints, objectName, toSelectedBones=True, maximumInfluences=10)
            skinClusterName = scList[0]
            sels = OpenMaya.MSelectionList()
            sels.add(skinClusterName)
            skinCluster = OpenMaya.MObject()
            sels.getDependNode(0, skinCluster)
            fnSkinCluster = OpenMayaAnim.MFnSkinCluster(skinCluster)

        bSkinPath = OpenMaya.MDagPath()
        fnSkinCluster.getPathAtIndex(fnSkinCluster.indexForOutputConnection(0), bSkinPath)
        if OpenMaya.MFnDagNode(bSkinPath).isIntermediateObject():
            bSkinPath = OpenMaya.MDagPath(shapeDagPath)

        weightDoubles = OpenMaya.MDoubleArray()
        singleIndexed = True
        vtxComponents = OpenMaya.MObject()
        fnVtxComp = OpenMaya.MFnSingleIndexedComponent()
        fnVtxCompDouble = OpenMaya.MFnDoubleIndexedComponent()

        if bSkinPath.node().apiType() == OpenMaya.MFn.kMesh:
            vtxComponents = fnVtxComp.create(OpenMaya.MFn.kMeshVertComponent)
        elif bSkinPath.node().apiType() == OpenMaya.MFn.kNurbsSurface:
            singleIndexed = False
            vtxComponents = fnVtxCompDouble.create(OpenMaya.MFn.kSurfaceCVComponent)
        elif bSkinPath.node().apiType() == OpenMaya.MFn.kNurbsCurve:
            vtxComponents = fnVtxComp.create(OpenMaya.MFn.kCurveCVComponent)

        counterValue = 0
        if not singleIndexed:
            currentU = 0
            currentV = 0
            cvsV = OpenMaya.MFnNurbsSurface(bSkinPath.node()).numCVsInV()
            formV = OpenMaya.MFnNurbsSurface(bSkinPath.node()).formInV()
            if formV == 3:
                cvsV -= 3

        vertexIter = OpenMaya.MItGeometry(bSkinPath)
        while not vertexIter.isDone():
            if singleIndexed:
                fnVtxComp.addElement(counterValue)
            else:
                fnVtxCompDouble.addElement(currentU, currentV)
                currentV += 1
                if currentV >= cvsV:
                    currentV = 0
                    currentU += 1

            weightStrings = weights[counterValue].split(' ')
            for wStr in weightStrings:
                weightDoubles.append(float(wStr))
            for _ in range(len(objectEmptyJoints)):
                weightDoubles.append(0.0)

            counterValue += 1
            vertexIter.next()

        mayafileJointsMapArray = OpenMaya.MIntArray()
        for idx in fileJointsMapArray:
            mayafileJointsMapArray.append(idx)
        for idx in objectEmptyJoints:
            mayafileJointsMapArray.append(idx)

        fnSkinCluster.setWeights(bSkinPath, vtxComponents, mayafileJointsMapArray, weightDoubles, 0)
    finally:
        if cmds.objExists(shape):
            cmds.setAttr('{}.visibility'.format(shape), shapeVisState)


def bLoadSkinValues(
    loadOnSelection,
    inputFile,
    namespace='',
    geometry=False,
    jointMapping=None,
    geoMapping=None,
    loadBlendShapes=None,
    targetGeos=None,
    loadSkinWeights=True
):
    """Load skin weights (.sw), geometry (.abc), and/or blendShapes (.shp)."""
    timeBefore = time.time()

    if loadBlendShapes is None:
        loadBlendShapes = bool(geometry)

    targetGeoSet = set(targetGeos) if targetGeos is not None else None

    cmds.undoInfo(openChunk=True, chunkName='deformerSaverLoad')
    try:
        if geometry:
            abcFilePath = getAbcFilePath(inputFile)
            if os.path.isfile(abcFilePath):
                if not cmds.pluginInfo('AbcImport', q=True, loaded=True):
                    cmds.loadPlugin('AbcImport', quiet=True)
                mel.eval('AbcImport -mode import "{}";'.format(abcFilePath))

        swFilePath = getSwFilePath(inputFile)
        if loadSkinWeights and os.path.isfile(swFilePath):
            joints = []
            weights = []
            PolygonObject = ""
            currentRawGeo = ""

            if loadOnSelection:
                sels = cmds.ls(sl=True)
                if sels:
                    meshes = cmds.listRelatives(sels[0], ni=True, shapes=True, type='mesh')
                    if meshes:
                        PolygonObject = meshes[0]
                if not PolygonObject:
                    print("You need to select a polygon object")
                    return

            with open(swFilePath, 'r') as inputFileHandle:
                FilePosition = 0
                for rawLine in inputFileHandle:
                    line = rawLine.strip()

                    if FilePosition != 0:
                        if not line.startswith("============"):
                            if FilePosition == 1:
                                rawJoint = line
                                if jointMapping and rawJoint in jointMapping and jointMapping[rawJoint]:
                                    mappedJoint = jointMapping[rawJoint]
                                else:
                                    mappedJoint = rawJoint

                                if namespace and not mappedJoint.startswith(namespace):
                                    finalJoint = namespace + mappedJoint
                                else:
                                    finalJoint = mappedJoint

                                joints.append(finalJoint)
                            elif FilePosition == 2:
                                if line:
                                    weights.append(line)
                                else:
                                    if targetGeoSet is None or currentRawGeo in targetGeoSet:
                                        bSkinObject(PolygonObject, joints, weights)
                                    PolygonObject = ""
                                    currentRawGeo = ""
                                    joints = []
                                    weights = []
                                    FilePosition = 0
                                    if loadOnSelection:
                                        break
                        else:
                            FilePosition = 2
                    else:
                        if not line:
                            continue
                        if not loadOnSelection:
                            rawGeo = line
                            currentRawGeo = rawGeo
                            if geoMapping and rawGeo in geoMapping and geoMapping[rawGeo]:
                                mappedGeo = geoMapping[rawGeo]
                            else:
                                mappedGeo = rawGeo

                            if namespace and not mappedGeo.startswith(namespace):
                                PolygonObject = namespace + mappedGeo
                            else:
                                PolygonObject = mappedGeo

                        FilePosition = 1

                        if cmds.objExists(PolygonObject) and (targetGeoSet is None or currentRawGeo in targetGeoSet):
                            cmds.select(PolygonObject, r=True)

            if FilePosition == 2 and weights and (targetGeoSet is None or currentRawGeo in targetGeoSet):
                bSkinObject(PolygonObject, joints, weights)

        if loadBlendShapes and not loadOnSelection:
            bLoadBlendShapes(inputFile, namespace=namespace, geoMapping=geoMapping, targetGeos=targetGeos)
    finally:
        cmds.undoInfo(closeChunk=True)

    print('done loading weights, it took ', (time.time() - timeBefore), ' seconds.')


# ---------------------------------------------------------------------
# UI Widgets
# ---------------------------------------------------------------------

class _TableCheckBox(QCheckBox):
    """High-contrast centered checkbox widget for dark-themed table cells."""

    def __init__(self, checked=True, parent=None):
        super(_TableCheckBox, self).__init__(parent)
        self.setChecked(checked)
        self._hovered = False
        self.setCursor(Qt.PointingHandCursor)

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def enterEvent(self, event):
        self._hovered = True
        self.update()
        super(_TableCheckBox, self).enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        self.update()
        super(_TableCheckBox, self).leaveEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        boxSize = 15
        x = (self.width() - boxSize) / 2.0
        y = (self.height() - boxSize) / 2.0
        rect = QRectF(x, y, boxSize, boxSize)

        if self.isChecked():
            bgColor = QColor("#4d9cf6") if self._hovered else QColor("#3884d8")
            borderColor = QColor("#8cc4ff") if self._hovered else QColor("#6bb0f5")
        else:
            bgColor = QColor("#323232") if self._hovered else QColor("#242424")
            borderColor = QColor("#d0d0d0") if self._hovered else QColor("#a0a0a0")

        painter.setPen(QPen(borderColor, 1.5))
        painter.setBrush(bgColor)
        painter.drawRoundedRect(rect, 3.0, 3.0)

        if self.isChecked():
            checkPen = QPen(QColor("#ffffff"), 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
            painter.setPen(checkPen)
            p1 = QPointF(x + 3.2, y + 7.6)
            p2 = QPointF(x + 6.3, y + 10.8)
            p3 = QPointF(x + 11.8, y + 4.4)
            painter.drawLine(p1, p2)
            painter.drawLine(p2, p3)


class _ComboBoxDelegate(QStyledItemDelegate):
    """Shared-model editable QComboBox delegate created on demand when editing a table cell."""

    def __init__(self, parent=None):
        super(_ComboBoxDelegate, self).__init__(parent)
        self._model = QStringListModel([""], self)

    def setItems(self, items):
        self._model.setStringList([""] + list(items or []))

    def createEditor(self, parent, option, index):
        combo = QComboBox(parent)
        combo.setEditable(True)
        combo.setInsertPolicy(QComboBox.NoInsert)
        combo.setModel(self._model)

        completer = QCompleter(self._model, combo)
        completer.setCaseSensitivity(Qt.CaseInsensitive)
        if hasattr(completer, 'setFilterMode') and hasattr(Qt, 'MatchContains'):
            completer.setFilterMode(Qt.MatchContains)
        combo.setCompleter(completer)
        return combo

    def setEditorData(self, editor, index):
        val = index.data(Qt.EditRole) or ""
        editor.setCurrentText(val)

    def setModelData(self, editor, model, index):
        model.setData(index, editor.currentText().strip(), Qt.EditRole)

    def updateEditorGeometry(self, editor, option, index):
        editor.setGeometry(option.rect)


class DeformerSaverUI(QDialog):
    GEO_COL_LOAD = 0
    GEO_COL_STATUS = 1
    GEO_COL_SW = 2
    GEO_COL_TARGET = 3

    JNT_COL_STATUS = 0
    JNT_COL_SW = 1
    JNT_COL_TARGET = 2

    def __init__(self, parent=None, initialTab=0, loadFile=None):
        if parent is None:
            parent = getMayaWindow()
        super(DeformerSaverUI, self).__init__(parent)

        self.setWindowFlags(
            self.windowFlags()
            | Qt.Window
            | Qt.WindowMinimizeButtonHint
            | Qt.WindowMaximizeButtonHint
            | Qt.WindowCloseButtonHint
        )
        self.setAttribute(Qt.WA_DeleteOnClose, False)
        self.setWindowTitle('DeformerSaver')
        self.resize(820, 680)

        self.sceneGeos = []
        self.sceneJoints = []
        self.objects = []
        self.objectJoints = {}
        self.uniqueJoints = []
        self._lastLoadedFile = None
        self._loadTabInitialized = False
        self._hasSkinObjs = False

        mainLayout = QVBoxLayout(self)
        mainLayout.setSpacing(6)

        self.mainTabWidget = QTabWidget()
        self.saveTab = QWidget()
        self.loadTab = QWidget()

        self._initSaveTab(self.saveTab)
        self._initLoadTab(self.loadTab)

        self.mainTabWidget.addTab(self.saveTab, "Save")
        self.mainTabWidget.addTab(self.loadTab, "Load")
        self.mainTabWidget.currentChanged.connect(self._onMainTabChanged)
        self.mainTabWidget.setCurrentIndex(initialTab if initialTab in (0, 1) else 0)
        mainLayout.addWidget(self.mainTabWidget)

        footerLayout = QHBoxLayout()
        self.descLabel = QLabel("(C) 2015 by Thomas Bittner | Updated by LEE SANGTAK")
        self.descLabel.setStyleSheet("color: #888888;")
        footerLayout.addWidget(self.descLabel)
        footerLayout.addStretch()

        self.closeButton = QPushButton("Close")
        self.closeButton.clicked.connect(self.close)
        footerLayout.addWidget(self.closeButton)
        mainLayout.addLayout(footerLayout)

        self._initDefaultPaths(loadFile=loadFile)
        self.refreshSaveSelection()
        if self.mainTabWidget.currentIndex() == 1:
            self._ensureLoadTabLoaded()
        else:
            self._updateLoadDataOptions(forceResetChecks=True, hasSkinObjs=False)
            self._updateLoadSummary()

    def _onMainTabChanged(self, index):
        if index == 1 and not self._loadTabInitialized:
            self._ensureLoadTabLoaded()

    def _ensureLoadTabLoaded(self):
        self._loadTabInitialized = True
        if self.loadFileLine.text().strip() and os.path.isfile(self.loadFileLine.text().strip()):
            self.refreshLoadTab(forceResetChecks=True)
        else:
            self._updateLoadDataOptions(forceResetChecks=True, hasSkinObjs=False)
            self._updateLoadSummary()

    def closeEvent(self, event):
        global mainWin
        mainWin = None
        event.accept()

    def _initDefaultPaths(self, loadFile=None):
        defaultDir = getDefaultSaveDir()
        selGeos = getSelectedGeometries()
        saveFileName = (selGeos[0].split('|')[-1].split(':')[-1] + EXT) if selGeos else ('fileName' + EXT)
        defaultSavePath = os.path.join(defaultDir, saveFileName).replace('\\', '/')
        self.saveFileLine.setText(defaultSavePath)

        initialLoadPath = loadFile or getLastFilePath()
        if initialLoadPath and os.path.isfile(initialLoadPath):
            self.loadFileLine.setText(initialLoadPath.replace('\\', '/'))

    # -----------------------------------------------------------------
    # Save Tab
    # -----------------------------------------------------------------
    def _initSaveTab(self, tab):
        layout = QVBoxLayout(tab)
        layout.setSpacing(8)

        # File Group
        fileGroup = QGroupBox("Output File")
        fileLayout = QHBoxLayout(fileGroup)
        self.saveFileLine = QLineEdit()
        self.saveBrowseButton = QPushButton("Browse...")
        self.saveBrowseButton.clicked.connect(self.selectSaveFile)
        fileLayout.addWidget(self.saveFileLine)
        fileLayout.addWidget(self.saveBrowseButton)
        layout.addWidget(fileGroup)

        # Export Options Group (independent checkboxes - Option A)
        optGroup = QGroupBox("Export Options")
        optLayout = QHBoxLayout(optGroup)
        self.saveSkinCheck = QCheckBox("Skin Weights (.sw)")
        self.saveSkinCheck.setChecked(True)
        self.saveSkinCheck.setToolTip("Export skin weights (.sw) for selected skinned geometries.")

        self.saveGeoCheck = QCheckBox("Geometry (.abc)")
        self.saveGeoCheck.setToolTip("Export selected geometries as neutral Alembic (.abc) alongside the .sw file.")

        self.saveBlendShapeCheck = QCheckBox("BlendShapes (.shp)")
        self.saveBlendShapeCheck.setToolTip("Export blendShape nodes affecting selected geometries into <file>_blendShapes/.")

        optLayout.addWidget(self.saveSkinCheck)
        optLayout.addSpacing(12)
        optLayout.addWidget(self.saveGeoCheck)
        optLayout.addSpacing(12)
        optLayout.addWidget(self.saveBlendShapeCheck)
        optLayout.addStretch()
        layout.addWidget(optGroup)

        # Selected Geometries Preview Group
        selGroup = QGroupBox("Selected Geometries")
        selLayout = QVBoxLayout(selGroup)

        selTopLayout = QHBoxLayout()
        self.saveSelSummaryLabel = QLabel("No geometries selected.")
        selTopLayout.addWidget(self.saveSelSummaryLabel)
        selTopLayout.addStretch()
        self.saveRefreshButton = QPushButton("Refresh Selection")
        self.saveRefreshButton.clicked.connect(self.refreshSaveSelection)
        selTopLayout.addWidget(self.saveRefreshButton)
        selLayout.addLayout(selTopLayout)

        self.saveSelTable = QTableWidget(0, 3)
        self._configureTable(self.saveSelTable, ["Geometry", "SkinCluster", "BlendShapes"], (260, 220, 260))
        selLayout.addWidget(self.saveSelTable)
        layout.addWidget(selGroup)

        # Save Action
        actionLayout = QHBoxLayout()
        actionLayout.addStretch()
        self.saveButton = QPushButton("Save")
        self.saveButton.setStyleSheet("font-weight: bold; padding: 6px 24px; background-color: #3870a0; color: white;")
        self.saveButton.clicked.connect(self.saveObjects)
        actionLayout.addWidget(self.saveButton)
        layout.addLayout(actionLayout)

    def selectSaveFile(self):
        currentText = self.saveFileLine.text().strip()
        startDir = os.path.dirname(currentText) if currentText else getDefaultSaveDir()
        if not os.path.isdir(startDir):
            startDir = getDefaultSaveDir()
        fileResult = cmds.fileDialog2(dir=startDir, fileMode=0, fileFilter="Skin Weights (*{})".format(EXT))
        if fileResult:
            self.saveFileLine.setText(fileResult[0].replace('\\', '/'))

    def refreshSaveSelection(self):
        selGeos = getSelectedGeometries()
        self.saveSelTable.setRowCount(len(selGeos))

        skinCount = 0
        bsTotalCount = 0

        for row, geo in enumerate(selGeos):
            shortName = geo.split('|')[-1]
            scObj = bFindSkinCluster(geo)
            scName = OpenMaya.MFnDependencyNode(scObj).name() if scObj is not False else "-"
            if scObj is not False:
                skinCount += 1

            bsNodes = [bs.split('|')[-1] for bs, _ in getGeometryBlendShapes([geo])]
            bsTotalCount += len(bsNodes)
            bsText = ", ".join(bsNodes) if bsNodes else "-"

            for col, text in enumerate((shortName, scName, bsText)):
                item = QTableWidgetItem(text)
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                item.setToolTip(text)
                if col == 1 and scObj is False:
                    item.setForeground(QColor("#888888"))
                elif col == 2 and not bsNodes:
                    item.setForeground(QColor("#888888"))
                self.saveSelTable.setItem(row, col, item)

        self.saveSelSummaryLabel.setText(
            "<b>{}</b> geometry(s) selected &nbsp;|&nbsp; <b>{}</b> with skinCluster &nbsp;|&nbsp; <b>{}</b> blendShape(s)".format(
                len(selGeos), skinCount, bsTotalCount
            )
        )

    def saveObjects(self):
        filePath = self.saveFileLine.text().strip()
        if not filePath:
            cmds.warning("Please specify an output .sw file path.")
            return

        if not filePath.lower().endswith(EXT):
            filePath += EXT
            self.saveFileLine.setText(filePath)

        saveSkin = self.saveSkinCheck.isChecked()
        saveGeo = self.saveGeoCheck.isChecked()
        saveBS = self.saveBlendShapeCheck.isChecked()
        if not (saveSkin or saveGeo or saveBS):
            QMessageBox.warning(self, "No Export Option Selected", "Please check at least one export option.")
            return

        selGeos = getSelectedGeometries()
        if not selGeos:
            QMessageBox.warning(self, "No Geometries Selected", "Please select at least one geometry in Maya to save.")
            return

        ok = bSaveSkinValues(
            filePath,
            geometry=saveGeo,
            blendShapes=saveBS,
            skinWeights=saveSkin
        )
        if ok:
            targetLoadPath = getSwFilePath(filePath)
            if not saveSkin:
                if saveGeo and os.path.isfile(getAbcFilePath(filePath)):
                    targetLoadPath = getAbcFilePath(filePath)
                elif saveBS:
                    manifestPath = os.path.join(getBlendShapeDir(filePath), 'manifest.json').replace('\\', '/')
                    if os.path.isfile(manifestPath):
                        targetLoadPath = manifestPath

            saveLastFilePath(targetLoadPath)
            self.loadFileLine.setText(targetLoadPath.replace('\\', '/'))
            self._loadTabInitialized = False
            self.refreshSaveSelection()
            cmds.inViewMessage(amg="<b>DeformerSaver:</b> Saved successfully.", pos='topCenter', fade=True)

    # -----------------------------------------------------------------
    # Load Tab (Integrated Remapper)
    # -----------------------------------------------------------------
    def _initLoadTab(self, tab):
        layout = QVBoxLayout(tab)
        layout.setSpacing(6)

        # File Header
        fileGroup = QGroupBox("Source File")
        fileLayout = QHBoxLayout(fileGroup)
        self.loadFileLine = QLineEdit()
        self.loadFileLine.setPlaceholderText("Select a .sw file to load...")
        self.loadFileLine.editingFinished.connect(self._onLoadFileEdited)

        self.loadBrowseButton = QPushButton("Browse...")
        self.loadBrowseButton.clicked.connect(self.selectLoadFile)

        self.loadRefreshSceneButton = QPushButton("Refresh Scene")
        self.loadRefreshSceneButton.clicked.connect(lambda: self.refreshLoadTab(forceResetChecks=False))

        fileLayout.addWidget(self.loadFileLine)
        fileLayout.addWidget(self.loadBrowseButton)
        fileLayout.addWidget(self.loadRefreshSceneButton)
        layout.addWidget(fileGroup)

        # Data to Load Options + Summary
        dataGroup = QGroupBox("Data to Load")
        dataVLayout = QVBoxLayout(dataGroup)
        dataVLayout.setSpacing(4)

        dataCheckLayout = QHBoxLayout()
        self.loadGeoCheck = QCheckBox("Geometry (.abc)")
        self.loadGeoCheck.toggled.connect(self._updateLoadSummary)
        self.loadSkinCheck = QCheckBox("Skin Weights (.sw)")
        self.loadSkinCheck.toggled.connect(self._updateLoadSummary)
        self.loadBlendShapeCheck = QCheckBox("BlendShapes (.shp)")
        self.loadBlendShapeCheck.toggled.connect(self._updateLoadSummary)

        dataCheckLayout.addWidget(self.loadGeoCheck)
        dataCheckLayout.addSpacing(12)
        dataCheckLayout.addWidget(self.loadSkinCheck)
        dataCheckLayout.addSpacing(12)
        dataCheckLayout.addWidget(self.loadBlendShapeCheck)
        dataCheckLayout.addStretch()
        dataVLayout.addLayout(dataCheckLayout)

        self.loadSummaryLabel = QLabel("No file loaded.")
        dataVLayout.addWidget(self.loadSummaryLabel)
        layout.addWidget(dataGroup)

        # Remapper Sub-Tabs
        self.remapTabWidget = QTabWidget()
        geoTab = QWidget()
        jointTab = QWidget()
        self._initGeoSubTab(geoTab)
        self._initJointSubTab(jointTab)
        self.remapTabWidget.addTab(geoTab, "Geometries")
        self.remapTabWidget.addTab(jointTab, "Joints")
        layout.addWidget(self.remapTabWidget)

        # Bottom Actions
        bottomLayout = QHBoxLayout()
        self.saveMappingButton = QPushButton("Save Mapping to .sw File")
        self.saveMappingButton.setToolTip("Permanently update geometry and joint names in the .sw file (creates a .bak backup)")
        self.saveMappingButton.clicked.connect(self.saveMappingToFile)
        bottomLayout.addWidget(self.saveMappingButton)

        bottomLayout.addStretch()

        self.loadButton = QPushButton("Load")
        self.loadButton.setStyleSheet("font-weight: bold; padding: 6px 24px; background-color: #3870a0; color: white;")
        self.loadButton.clicked.connect(self.loadFromTab)
        bottomLayout.addWidget(self.loadButton)
        layout.addLayout(bottomLayout)

    def _configureTable(self, table, headers, colWidths):
        """Configure a table widget with interactively resizable columns."""
        table.setHorizontalHeaderLabels(headers)
        header = table.horizontalHeader()
        if hasattr(header, 'setSectionResizeMode'):
            header.setSectionResizeMode(QHeaderView.Interactive)
        else:
            header.setResizeMode(QHeaderView.Interactive)
        header.setStretchLastSection(False)
        header.setMinimumSectionSize(40)

        for col, width in enumerate(colWidths):
            table.setColumnWidth(col, width)

        table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        table.verticalHeader().setDefaultSectionSize(26)

    def _getCellText(self, table, row, col):
        item = table.item(row, col)
        return item.text().strip() if item else ""

    def _setCellText(self, table, row, col, text):
        item = table.item(row, col)
        if item:
            item.setText(text)
        else:
            table.setItem(row, col, QTableWidgetItem(text))

    # ------------------ Geometries Sub-Tab ------------------
    def _initGeoSubTab(self, tab):
        layout = QVBoxLayout(tab)
        layout.setSpacing(6)

        toolsLayout = QHBoxLayout()
        self.geoShowMissingCheck = QCheckBox("Show Missing / Mapped Only")
        self.geoShowMissingCheck.setChecked(False)
        self.geoShowMissingCheck.toggled.connect(self.applyGeoFilter)
        toolsLayout.addWidget(self.geoShowMissingCheck)

        toolsLayout.addSpacing(10)
        toolsLayout.addWidget(QLabel("Filter:"))
        self.geoFilterEdit = QLineEdit()
        self.geoFilterEdit.setPlaceholderText("Search geometry name...")
        self.geoFilterEdit.textChanged.connect(self.applyGeoFilter)
        toolsLayout.addWidget(self.geoFilterEdit)

        self.geoAutoMatchAllButton = QPushButton("Smart Auto Match All")
        self.geoAutoMatchAllButton.clicked.connect(self.autoMatchAllGeos)
        toolsLayout.addWidget(self.geoAutoMatchAllButton)
        layout.addLayout(toolsLayout)

        self.geoTable = QTableWidget(0, 4)
        self._configureTable(
            self.geoTable,
            ["Load", "Status", "SW File Geometry", "Scene Target Geometry"],
            (45, 85, 310, 310)
        )
        self.geoTable.setEditTriggers(
            QAbstractItemView.DoubleClicked
            | QAbstractItemView.SelectedClicked
            | QAbstractItemView.EditKeyPressed
        )
        self._geoDelegate = _ComboBoxDelegate(self.geoTable)
        self.geoTable.setItemDelegateForColumn(self.GEO_COL_TARGET, self._geoDelegate)
        self.geoTable.cellDoubleClicked.connect(self.onGeoCellDoubleClicked)
        self.geoTable.itemChanged.connect(self._onGeoItemChanged)
        layout.addWidget(self.geoTable)

        selLayout = QHBoxLayout()
        self.geoCheckAllButton = QPushButton("Check All")
        self.geoCheckAllButton.clicked.connect(lambda: self.setAllVisibleGeosChecked(True))
        selLayout.addWidget(self.geoCheckAllButton)

        self.geoUncheckAllButton = QPushButton("Uncheck All")
        self.geoUncheckAllButton.clicked.connect(lambda: self.setAllVisibleGeosChecked(False))
        selLayout.addWidget(self.geoUncheckAllButton)

        self.geoCheckFromMayaButton = QPushButton("Check from Maya Selection")
        self.geoCheckFromMayaButton.setToolTip("Check only geometries currently selected in Maya viewport/outliner")
        self.geoCheckFromMayaButton.clicked.connect(self.checkGeosFromMayaSelection)
        selLayout.addWidget(self.geoCheckFromMayaButton)

        self.geoAssignButton = QPushButton("Assign Selected from Maya")
        self.geoAssignButton.setToolTip("Assign selected mesh/curve from Maya viewport/outliner to table row(s)")
        self.geoAssignButton.clicked.connect(self.assignSelectedGeosFromMaya)
        selLayout.addWidget(self.geoAssignButton)

        selLayout.addStretch()
        layout.addLayout(selLayout)

    def _populateGeoTable(self):
        self._geoDelegate.setItems(self.sceneGeos)
        self.geoTable.setUpdatesEnabled(False)
        self.geoTable.blockSignals(True)
        try:
            self.geoTable.setRowCount(len(self.objects))
            sceneGeoSet = set(self.sceneGeos)

            for row, fg in enumerate(self.objects):
                cb = _TableCheckBox(checked=True)
                cb.toggled.connect(lambda _checked: self._updateLoadSummary())

                statusItem = QTableWidgetItem()
                statusItem.setTextAlignment(Qt.AlignCenter)
                statusItem.setFlags(statusItem.flags() & ~Qt.ItemIsEditable)

                fgItem = QTableWidgetItem(fg)
                fgItem.setFlags(fgItem.flags() & ~Qt.ItemIsEditable)
                fgItem.setToolTip(fg)

                if fg in sceneGeoSet:
                    targetText = fg
                    statusItem.setText("Found")
                    statusItem.setForeground(QColor("#5cb85c"))
                else:
                    suggested = autoMatchGeometry(fg, self.sceneGeos)
                    if suggested:
                        targetText = suggested
                        statusItem.setText("Suggested")
                        statusItem.setForeground(QColor("#f0ad4e"))
                    else:
                        targetText = ""
                        statusItem.setText("Missing")
                        statusItem.setForeground(QColor("#d9534f"))

                targetItem = QTableWidgetItem(targetText)

                self.geoTable.setCellWidget(row, self.GEO_COL_LOAD, cb)
                self.geoTable.setItem(row, self.GEO_COL_STATUS, statusItem)
                self.geoTable.setItem(row, self.GEO_COL_SW, fgItem)
                self.geoTable.setItem(row, self.GEO_COL_TARGET, targetItem)
        finally:
            self.geoTable.blockSignals(False)
            self.geoTable.setUpdatesEnabled(True)

    def _getGeoCheckBox(self, row):
        return self.geoTable.cellWidget(row, self.GEO_COL_LOAD)

    def getCheckedGeos(self):
        checked = []
        for r in range(self.geoTable.rowCount()):
            cb = self._getGeoCheckBox(r)
            fgItem = self.geoTable.item(r, self.GEO_COL_SW)
            if cb and fgItem and cb.isChecked():
                checked.append(fgItem.text())
        return checked

    def setAllVisibleGeosChecked(self, checked):
        for r in range(self.geoTable.rowCount()):
            if self.geoTable.isRowHidden(r):
                continue
            cb = self._getGeoCheckBox(r)
            if cb:
                cb.blockSignals(True)
                cb.setChecked(checked)
                cb.blockSignals(False)
        self._updateLoadSummary()

    def checkGeosFromMayaSelection(self):
        sels = cmds.ls(sl=True) or []
        if not sels:
            cmds.warning("Please select geometry in Maya.")
            return

        selectedNames = set()
        for s in sels:
            if cmds.nodeType(s) in ('mesh', 'nurbsCurve', 'nurbsSurface'):
                parents = cmds.listRelatives(s, p=True) or []
                for p in parents:
                    short = p.split('|')[-1]
                    selectedNames.add(short)
                    selectedNames.add(_stripNamespace(short))
            else:
                short = s.split('|')[-1]
                selectedNames.add(short)
                selectedNames.add(_stripNamespace(short))

        matchedRows = set()
        for r in range(self.geoTable.rowCount()):
            fg = self._getCellText(self.geoTable, r, self.GEO_COL_SW)
            tg = self._getCellText(self.geoTable, r, self.GEO_COL_TARGET)
            if (fg and (fg in selectedNames or _stripNamespace(fg) in selectedNames)) or (
                tg and (tg in selectedNames or _stripNamespace(tg) in selectedNames)
            ):
                matchedRows.add(r)

        if not matchedRows:
            cmds.warning("No table geometries match the current Maya selection.")
            return

        for r in range(self.geoTable.rowCount()):
            cb = self._getGeoCheckBox(r)
            if cb:
                cb.blockSignals(True)
                cb.setChecked(r in matchedRows)
                cb.blockSignals(False)
        self._updateLoadSummary()
        cmds.inViewMessage(
            amg="<b>DeformerSaver:</b> Checked {} geometry(s) from Maya selection.".format(len(matchedRows)),
            pos='topCenter',
            fade=True
        )

    def _updateGeoRowStatus(self, row, sceneGeoSet=None):
        fgItem = self.geoTable.item(row, self.GEO_COL_SW)
        statusItem = self.geoTable.item(row, self.GEO_COL_STATUS)
        if not fgItem or not statusItem:
            return
        fg = fgItem.text()
        text = self._getCellText(self.geoTable, row, self.GEO_COL_TARGET)
        if sceneGeoSet is None:
            sceneGeoSet = set(self.sceneGeos)
        inScene = (text in sceneGeoSet or (text and cmds.objExists(text)))

        if not text or not inScene:
            statusItem.setText("Missing")
            statusItem.setForeground(QColor("#d9534f"))
        elif text == fg:
            statusItem.setText("Found")
            statusItem.setForeground(QColor("#5cb85c"))
        else:
            statusItem.setText("Mapped")
            statusItem.setForeground(QColor("#5bc0de"))

    def _onGeoItemChanged(self, item):
        if item and item.column() == self.GEO_COL_TARGET:
            self.geoTable.blockSignals(True)
            try:
                self._updateGeoRowStatus(item.row())
            finally:
                self.geoTable.blockSignals(False)
            self._updateLoadSummary()

    def onGeoCellDoubleClicked(self, row, col):
        if col == self.GEO_COL_SW:
            tg = self._getCellText(self.geoTable, row, self.GEO_COL_TARGET)
            if tg and cmds.objExists(tg):
                cmds.select(tg, r=True)

    def applyGeoFilter(self):
        onlyMissing = self.geoShowMissingCheck.isChecked()
        filterText = self.geoFilterEdit.text().strip().lower()

        for r in range(self.geoTable.rowCount()):
            stItem = self.geoTable.item(r, self.GEO_COL_STATUS)
            fgItem = self.geoTable.item(r, self.GEO_COL_SW)
            if not stItem or not fgItem:
                continue

            status = stItem.text()
            fg = fgItem.text().lower()
            tg = self._getCellText(self.geoTable, r, self.GEO_COL_TARGET).lower()

            hide = False
            if onlyMissing and status == "Found":
                hide = True
            if filterText and (filterText not in fg and filterText not in tg):
                hide = True

            self.geoTable.setRowHidden(r, hide)

    def autoMatchAllGeos(self):
        self.sceneGeos = getSceneGeometryNames()
        self._geoDelegate.setItems(self.sceneGeos)
        sceneGeoSet = set(self.sceneGeos)

        selectedRows = sorted(list(set(idx.row() for idx in self.geoTable.selectedIndexes())))
        if selectedRows:
            targetRows = selectedRows
        else:
            targetRows = [
                r for r in range(self.geoTable.rowCount())
                if self.geoTable.item(r, self.GEO_COL_SW)
                and self.geoTable.item(r, self.GEO_COL_SW).text() not in sceneGeoSet
            ]

        matchedCount = 0
        self.geoTable.blockSignals(True)
        try:
            for r in targetRows:
                fg = self._getCellText(self.geoTable, r, self.GEO_COL_SW)
                if not fg:
                    continue
                suggested = autoMatchGeometry(fg, self.sceneGeos)
                if suggested:
                    self._setCellText(self.geoTable, r, self.GEO_COL_TARGET, suggested)
                    matchedCount += 1
                else:
                    self._setCellText(self.geoTable, r, self.GEO_COL_TARGET, "")
                self._updateGeoRowStatus(r, sceneGeoSet)
        finally:
            self.geoTable.blockSignals(False)

        self._updateLoadSummary()
        self.applyGeoFilter()
        cmds.inViewMessage(amg="<b>DeformerSaver:</b> Auto-matched {} geometry(s).".format(matchedCount), pos='topCenter', fade=True)

    def assignSelectedGeosFromMaya(self):
        sels = cmds.ls(sl=True) or []
        if not sels:
            cmds.warning("Please select geometry in Maya.")
            return

        selectedTransforms = []
        for s in sels:
            if cmds.nodeType(s) in ('mesh', 'nurbsCurve', 'nurbsSurface'):
                parent = cmds.listRelatives(s, p=True)
                if parent:
                    selectedTransforms.append(parent[0].split('|')[-1])
            else:
                shapes = cmds.listRelatives(s, s=True, ni=True, type=['mesh', 'nurbsCurve', 'nurbsSurface'])
                if shapes:
                    selectedTransforms.append(s.split('|')[-1])

        if not selectedTransforms:
            selectedTransforms = [s.split('|')[-1] for s in sels]

        self._assignNamesToTable(self.geoTable, self.GEO_COL_TARGET, selectedTransforms, "Geometries", self._updateGeoRowStatus)

    def getGeoMappingDict(self):
        mapping = {}
        for r in range(self.geoTable.rowCount()):
            fg = self._getCellText(self.geoTable, r, self.GEO_COL_SW)
            tg = self._getCellText(self.geoTable, r, self.GEO_COL_TARGET)
            if fg and tg:
                mapping[fg] = tg
        return mapping

    # ------------------ Joints Sub-Tab ------------------
    def _initJointSubTab(self, tab):
        layout = QVBoxLayout(tab)
        layout.setSpacing(6)

        toolsLayout = QHBoxLayout()
        self.jointShowMissingCheck = QCheckBox("Show Missing / Mapped Only")
        self.jointShowMissingCheck.setChecked(True)
        self.jointShowMissingCheck.toggled.connect(self.applyJointFilter)
        toolsLayout.addWidget(self.jointShowMissingCheck)

        toolsLayout.addSpacing(10)
        toolsLayout.addWidget(QLabel("Filter:"))
        self.jointFilterEdit = QLineEdit()
        self.jointFilterEdit.setPlaceholderText("Search joint name...")
        self.jointFilterEdit.textChanged.connect(self.applyJointFilter)
        toolsLayout.addWidget(self.jointFilterEdit)

        self.jointAutoMatchAllButton = QPushButton("Smart Auto Match All")
        self.jointAutoMatchAllButton.clicked.connect(self.autoMatchAllJoints)
        toolsLayout.addWidget(self.jointAutoMatchAllButton)
        layout.addLayout(toolsLayout)

        replaceGroup = QGroupBox("Batch Search & Replace")
        replaceLayout = QHBoxLayout(replaceGroup)
        replaceLayout.setContentsMargins(6, 6, 6, 6)
        replaceLayout.addWidget(QLabel("Search:"))
        self.searchEdit = QLineEdit()
        self.searchEdit.setPlaceholderText("e.g. old_")
        replaceLayout.addWidget(self.searchEdit)

        replaceLayout.addWidget(QLabel("Replace:"))
        self.replaceEdit = QLineEdit()
        self.replaceEdit.setPlaceholderText("e.g. new_")
        replaceLayout.addWidget(self.replaceEdit)

        self.applyRuleButton = QPushButton("Apply Rule")
        self.applyRuleButton.clicked.connect(self.applyBatchRule)
        replaceLayout.addWidget(self.applyRuleButton)
        layout.addWidget(replaceGroup)

        self.jointTable = QTableWidget(0, 3)
        self._configureTable(
            self.jointTable,
            ["Status", "SW File Joint", "Scene Target Joint"],
            (85, 330, 330)
        )
        self.jointTable.setEditTriggers(
            QAbstractItemView.DoubleClicked
            | QAbstractItemView.SelectedClicked
            | QAbstractItemView.EditKeyPressed
        )
        self._jointDelegate = _ComboBoxDelegate(self.jointTable)
        self.jointTable.setItemDelegateForColumn(self.JNT_COL_TARGET, self._jointDelegate)
        self.jointTable.cellDoubleClicked.connect(self.onJointCellDoubleClicked)
        self.jointTable.itemChanged.connect(self._onJointItemChanged)
        layout.addWidget(self.jointTable)

        selLayout = QHBoxLayout()
        self.jointAssignButton = QPushButton("Assign Selected from Maya")
        self.jointAssignButton.clicked.connect(self.assignSelectedJointsFromMaya)
        selLayout.addWidget(self.jointAssignButton)
        selLayout.addStretch()
        layout.addLayout(selLayout)

    def _populateJointTable(self):
        self._jointDelegate.setItems(self.sceneJoints)
        self.jointTable.setUpdatesEnabled(False)
        self.jointTable.blockSignals(True)
        try:
            self.jointTable.setRowCount(len(self.uniqueJoints))
            sceneJointSet = set(self.sceneJoints)

            for row, fj in enumerate(self.uniqueJoints):
                statusItem = QTableWidgetItem()
                statusItem.setTextAlignment(Qt.AlignCenter)
                statusItem.setFlags(statusItem.flags() & ~Qt.ItemIsEditable)

                fjItem = QTableWidgetItem(fj)
                fjItem.setFlags(fjItem.flags() & ~Qt.ItemIsEditable)
                fjItem.setToolTip(fj)

                if fj in sceneJointSet:
                    targetText = fj
                    statusItem.setText("Found")
                    statusItem.setForeground(QColor("#5cb85c"))
                else:
                    suggested = autoMatchJoint(fj, self.sceneJoints)
                    if suggested:
                        targetText = suggested
                        statusItem.setText("Suggested")
                        statusItem.setForeground(QColor("#f0ad4e"))
                    else:
                        targetText = ""
                        statusItem.setText("Missing")
                        statusItem.setForeground(QColor("#d9534f"))

                targetItem = QTableWidgetItem(targetText)

                self.jointTable.setItem(row, self.JNT_COL_STATUS, statusItem)
                self.jointTable.setItem(row, self.JNT_COL_SW, fjItem)
                self.jointTable.setItem(row, self.JNT_COL_TARGET, targetItem)
        finally:
            self.jointTable.blockSignals(False)
            self.jointTable.setUpdatesEnabled(True)

    def _updateJointRowStatus(self, row, sceneJointSet=None):
        fjItem = self.jointTable.item(row, self.JNT_COL_SW)
        statusItem = self.jointTable.item(row, self.JNT_COL_STATUS)
        if not fjItem or not statusItem:
            return
        fj = fjItem.text()
        text = self._getCellText(self.jointTable, row, self.JNT_COL_TARGET)
        if sceneJointSet is None:
            sceneJointSet = set(self.sceneJoints)
        inScene = (text in sceneJointSet or (text and cmds.objExists(text)))

        if not text or not inScene:
            statusItem.setText("Missing")
            statusItem.setForeground(QColor("#d9534f"))
        elif text == fj:
            statusItem.setText("Found")
            statusItem.setForeground(QColor("#5cb85c"))
        else:
            statusItem.setText("Mapped")
            statusItem.setForeground(QColor("#5bc0de"))

    def _onJointItemChanged(self, item):
        if item and item.column() == self.JNT_COL_TARGET:
            self.jointTable.blockSignals(True)
            try:
                self._updateJointRowStatus(item.row())
            finally:
                self.jointTable.blockSignals(False)
            self._updateLoadSummary()

    def onJointCellDoubleClicked(self, row, col):
        if col == self.JNT_COL_SW:
            tj = self._getCellText(self.jointTable, row, self.JNT_COL_TARGET)
            if tj and cmds.objExists(tj):
                cmds.select(tj, r=True)

    def applyJointFilter(self):
        onlyMissing = self.jointShowMissingCheck.isChecked()
        filterText = self.jointFilterEdit.text().strip().lower()

        for r in range(self.jointTable.rowCount()):
            stItem = self.jointTable.item(r, self.JNT_COL_STATUS)
            fjItem = self.jointTable.item(r, self.JNT_COL_SW)
            if not stItem or not fjItem:
                continue

            status = stItem.text()
            fj = fjItem.text().lower()
            tj = self._getCellText(self.jointTable, r, self.JNT_COL_TARGET).lower()

            hide = False
            if onlyMissing and status == "Found":
                hide = True
            if filterText and (filterText not in fj and filterText not in tj):
                hide = True

            self.jointTable.setRowHidden(r, hide)

    def autoMatchAllJoints(self):
        self.sceneJoints = getSceneJointNames()
        self._jointDelegate.setItems(self.sceneJoints)
        sceneJointSet = set(self.sceneJoints)

        selectedRows = sorted(list(set(idx.row() for idx in self.jointTable.selectedIndexes())))
        if selectedRows:
            targetRows = selectedRows
        else:
            targetRows = [
                r for r in range(self.jointTable.rowCount())
                if self.jointTable.item(r, self.JNT_COL_SW)
                and self.jointTable.item(r, self.JNT_COL_SW).text() not in sceneJointSet
            ]

        matchedCount = 0
        self.jointTable.blockSignals(True)
        try:
            for r in targetRows:
                fj = self._getCellText(self.jointTable, r, self.JNT_COL_SW)
                if not fj:
                    continue
                suggested = autoMatchJoint(fj, self.sceneJoints)
                if suggested:
                    self._setCellText(self.jointTable, r, self.JNT_COL_TARGET, suggested)
                    matchedCount += 1
                else:
                    self._setCellText(self.jointTable, r, self.JNT_COL_TARGET, "")
                self._updateJointRowStatus(r, sceneJointSet)
        finally:
            self.jointTable.blockSignals(False)

        self._updateLoadSummary()
        self.applyJointFilter()
        cmds.inViewMessage(amg="<b>DeformerSaver:</b> Auto-matched {} joint(s).".format(matchedCount), pos='topCenter', fade=True)

    def applyBatchRule(self):
        searchTxt = self.searchEdit.text()
        replaceTxt = self.replaceEdit.text()
        if not searchTxt:
            cmds.warning("Please enter a search string.")
            return

        sceneJointSet = set(self.sceneJoints)
        appliedCount = 0
        self.jointTable.blockSignals(True)
        try:
            for r in range(self.jointTable.rowCount()):
                stItem = self.jointTable.item(r, self.JNT_COL_STATUS)
                fj = self._getCellText(self.jointTable, r, self.JNT_COL_SW)
                if not fj or not stItem or stItem.text() == "Found":
                    continue
                if searchTxt in fj:
                    self._setCellText(self.jointTable, r, self.JNT_COL_TARGET, fj.replace(searchTxt, replaceTxt))
                    self._updateJointRowStatus(r, sceneJointSet)
                    appliedCount += 1
        finally:
            self.jointTable.blockSignals(False)

        self._updateLoadSummary()
        cmds.inViewMessage(amg="<b>DeformerSaver:</b> Applied rule to {} joint(s).".format(appliedCount), pos='topCenter', fade=True)

    def assignSelectedJointsFromMaya(self):
        selJoints = cmds.ls(sl=True, type='joint') or []
        if not selJoints:
            cmds.warning("Please select at least one joint in Maya.")
            return
        selShort = [j.split('|')[-1] for j in selJoints]
        self._assignNamesToTable(self.jointTable, self.JNT_COL_TARGET, selShort, "Joints", self._updateJointRowStatus)

    def _assignNamesToTable(self, table, targetCol, names, tableLabel, statusUpdater):
        selectedRows = sorted(list(set(idx.row() for idx in table.selectedIndexes())))
        if not selectedRows:
            curr = table.currentRow()
            if curr >= 0:
                selectedRows = [curr]
        if not selectedRows:
            cmds.warning("Please select row(s) in the {} table.".format(tableLabel))
            return

        table.blockSignals(True)
        try:
            if len(names) == 1:
                for row in selectedRows:
                    self._setCellText(table, row, targetCol, names[0])
                    statusUpdater(row)
            else:
                for i, row in enumerate(selectedRows):
                    if i < len(names):
                        self._setCellText(table, row, targetCol, names[i])
                        statusUpdater(row)
        finally:
            table.blockSignals(False)
        self._updateLoadSummary()

    def getJointMappingDict(self):
        mapping = {}
        for r in range(self.jointTable.rowCount()):
            fj = self._getCellText(self.jointTable, r, self.JNT_COL_SW)
            tj = self._getCellText(self.jointTable, r, self.JNT_COL_TARGET)
            if fj and tj:
                mapping[fj] = tj
        return mapping

    # ------------------ Load Tab State & Execution ------------------
    def selectLoadFile(self):
        currentText = self.loadFileLine.text().strip()
        startDir = os.path.dirname(currentText) if currentText else getDefaultSaveDir()
        if not os.path.isdir(startDir):
            startDir = getDefaultSaveDir()
        fileResult = cmds.fileDialog2(
            dir=startDir,
            fileMode=1,
            fileFilter="Deformer Files (*.sw *.abc manifest.json);;Skin Weights (*.sw);;Alembic (*.abc);;All Files (*.*)"
        )
        if fileResult:
            chosen = fileResult[0].replace('\\', '/')
            self.loadFileLine.setText(chosen)
            saveLastFilePath(chosen)
            self.refreshLoadTab(forceResetChecks=True)

    def _onLoadFileEdited(self):
        filePath = self.loadFileLine.text().strip()
        if filePath != self._lastLoadedFile:
            self.refreshLoadTab(forceResetChecks=True)

    def _updateLoadDataOptions(self, forceResetChecks=False, hasSkinObjs=None):
        filePath = self.loadFileLine.text().strip()
        swPath = getSwFilePath(filePath) if filePath else ''
        swExists = bool(swPath and os.path.isfile(swPath))
        abcExists = bool(filePath and os.path.isfile(getAbcFilePath(filePath)))
        bsExists = bool(filePath and os.path.isfile(os.path.join(getBlendShapeDir(filePath), 'manifest.json')))
        if hasSkinObjs is None:
            hasSkinObjs = self._hasSkinObjs

        for cb, label, available, defaultChecked in (
            (self.loadGeoCheck, "Geometry (.abc)", abcExists, abcExists),
            (self.loadSkinCheck, "Skin Weights (.sw)", swExists and hasSkinObjs, swExists and hasSkinObjs),
            (self.loadBlendShapeCheck, "BlendShapes (.shp)", bsExists, bsExists),
        ):
            cb.blockSignals(True)
            cb.setEnabled(available)
            cb.setText(label if available else "{} [Not Found]".format(label))
            if forceResetChecks:
                cb.setChecked(defaultChecked)
            elif not available:
                cb.setChecked(False)
            cb.blockSignals(False)

    def refreshLoadTab(self, forceResetChecks=False):
        self._loadTabInitialized = True
        filePath = self.loadFileLine.text().strip()
        self._lastLoadedFile = filePath
        self.sceneGeos = getSceneGeometryNames()
        self.sceneJoints = getSceneJointNames()

        swPath = getSwFilePath(filePath) if filePath else ''
        swObjs, self.objectJoints, self.uniqueJoints = parseSwFileJoints(swPath)
        self._hasSkinObjs = bool(swObjs or self.uniqueJoints)
        manifestGeos = getManifestGeometries(filePath)
        combined = list(swObjs)
        seen = set(combined)
        for mg in manifestGeos:
            if mg not in seen:
                seen.add(mg)
                combined.append(mg)
        self.objects = combined

        self._updateLoadDataOptions(forceResetChecks=forceResetChecks, hasSkinObjs=self._hasSkinObjs)
        self._populateGeoTable()
        self._populateJointTable()
        self.applyGeoFilter()
        self.applyJointFilter()
        self._updateLoadSummary()

    def _updateLoadSummary(self):
        geoTotal = self.geoTable.rowCount()
        geoChecked = 0
        geoMissing = 0
        willImportAbc = self.loadGeoCheck.isChecked() and self.loadGeoCheck.isEnabled()

        for r in range(geoTotal):
            cb = self._getGeoCheckBox(r)
            if not cb or not cb.isChecked():
                continue
            geoChecked += 1
            stItem = self.geoTable.item(r, self.GEO_COL_STATUS)
            if stItem and stItem.text() == "Missing" and not willImportAbc:
                geoMissing += 1

        jointTotal = self.jointTable.rowCount()
        jointMissing = sum(
            1 for r in range(jointTotal)
            if self.jointTable.item(r, self.JNT_COL_STATUS)
            and self.jointTable.item(r, self.JNT_COL_STATUS).text() == "Missing"
        )

        abcNote = " (will import .abc)" if willImportAbc else ""
        self.loadSummaryLabel.setText(
            "<b>Geometries:</b> {}/{} selected (<span style='color:{};'>{} missing{}</span>) &nbsp;|&nbsp; "
            "<b>Joints:</b> {} total (<span style='color:{};'>{} missing</span>)".format(
                geoChecked, geoTotal, "#d9534f" if geoMissing else "#5cb85c", geoMissing, abcNote,
                jointTotal, "#d9534f" if jointMissing else "#5cb85c", jointMissing
            )
        )

    def saveMappingToFile(self):
        filePath = self.loadFileLine.text().strip()
        swPath = getSwFilePath(filePath) if filePath else ''
        if not swPath or not os.path.isfile(swPath):
            cmds.warning("Skin weights file does not exist: {}".format(swPath or filePath))
            return

        geoMap = self.getGeoMappingDict()
        jointMap = self.getJointMappingDict()
        if not geoMap and not jointMap:
            cmds.warning("No mappings to save.")
            return

        res = QMessageBox.question(
            self,
            "Save Mapping to .sw File",
            "This will update geometry and joint names directly in the .sw file.\nA backup file (.sw.bak) will be created.\nDo you want to continue?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.Yes
        )
        if res != QMessageBox.Yes:
            return

        success = updateSwFileWithMapping(swPath, jointMapping=jointMap, geoMapping=geoMap, backup=True)
        if success:
            QMessageBox.information(
                self,
                "Success",
                "Successfully updated mapping in:\n{}\n\nBackup created at:\n{}.bak".format(swPath, swPath)
            )
            self.refreshLoadTab(forceResetChecks=False)

    def loadFromTab(self):
        filePath = self.loadFileLine.text().strip()
        if not filePath:
            cmds.warning("Please specify a file to load.")
            return
        swExists = os.path.isfile(getSwFilePath(filePath))
        abcExists = os.path.isfile(getAbcFilePath(filePath))
        bsExists = os.path.isfile(os.path.join(getBlendShapeDir(filePath), 'manifest.json'))
        if not (swExists or abcExists or bsExists):
            cmds.warning("No deformer files found for: {}".format(filePath))
            return

        loadGeo = self.loadGeoCheck.isChecked() and self.loadGeoCheck.isEnabled()
        loadSkin = self.loadSkinCheck.isChecked() and self.loadSkinCheck.isEnabled()
        loadBS = self.loadBlendShapeCheck.isChecked() and self.loadBlendShapeCheck.isEnabled()

        if not (loadGeo or loadSkin or loadBS):
            QMessageBox.warning(self, "No Data Selected", "Please select at least one data type to load.")
            return

        checkedGeos = self.getCheckedGeos()
        if (loadSkin or loadBS) and self.geoTable.rowCount() > 0 and not checkedGeos:
            QMessageBox.warning(self, "No Geometries Selected", "Please check at least one geometry to load.")
            return

        checkedGeoSet = set(checkedGeos)
        requiredJoints = set()
        for fg in checkedGeos:
            requiredJoints.update(self.objectJoints.get(fg, []))

        geoMap = self.getGeoMappingDict()
        jointMap = self.getJointMappingDict()
        sceneGeoSet = set(self.sceneGeos)
        sceneJointSet = set(self.sceneJoints)

        unmappedGeos = []
        if (loadSkin or loadBS) and not loadGeo:
            for r in range(self.geoTable.rowCount()):
                fg = self._getCellText(self.geoTable, r, self.GEO_COL_SW)
                if not fg or fg not in checkedGeoSet:
                    continue
                tg = self._getCellText(self.geoTable, r, self.GEO_COL_TARGET)
                inScene = (tg in sceneGeoSet or (tg and cmds.objExists(tg)))
                if not inScene:
                    unmappedGeos.append(fg)

        unmappedJoints = []
        if loadSkin:
            for r in range(self.jointTable.rowCount()):
                fj = self._getCellText(self.jointTable, r, self.JNT_COL_SW)
                if not fj or fj not in requiredJoints:
                    continue
                tj = self._getCellText(self.jointTable, r, self.JNT_COL_TARGET)
                inScene = (tj in sceneJointSet or (tj and cmds.objExists(tj)))
                if not inScene:
                    unmappedJoints.append(fj)

        if unmappedGeos or unmappedJoints:
            warnLines = []
            if unmappedGeos:
                warnLines.append("Geometries ({} unmapped):\n - {}".format(len(unmappedGeos), "\n - ".join(unmappedGeos[:5])))
            if unmappedJoints:
                warnLines.append("Joints ({} unmapped):\n - {}".format(len(unmappedJoints), "\n - ".join(unmappedJoints[:5])))

            res = QMessageBox.warning(
                self,
                "Unmapped Influences / Geometries",
                "Some items are still missing or not properly mapped:\n\n{}\n\nDo you still want to proceed with loading?".format(
                    "\n\n".join(warnLines)
                ),
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No
            )
            if res != QMessageBox.Yes:
                return

        try:
            saveLastFilePath(filePath)
            bLoadSkinValues(
                loadOnSelection=False,
                inputFile=filePath,
                namespace='',
                geometry=loadGeo,
                jointMapping=jointMap,
                geoMapping=geoMap,
                loadBlendShapes=loadBS,
                targetGeos=checkedGeos if checkedGeos else None,
                loadSkinWeights=loadSkin
            )
            self.refreshLoadTab(forceResetChecks=False)
            cmds.inViewMessage(amg="<b>DeformerSaver:</b> Load completed.", pos='topCenter', fade=True)
        except Exception as e:
            QMessageBox.critical(self, "Error Loading", "An error occurred while loading:\n{}".format(e))


bSkinSaverUI = DeformerSaverUI
