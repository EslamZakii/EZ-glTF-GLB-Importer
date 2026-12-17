"""glTF node animations (translation / rotation / scale) -> Maya anim curves."""
import maya.api.OpenMaya as om
import maya.api.OpenMayaAnim as oma

from ez_gltf_importer.quaternion import densify_rotation_keys

PATH_ATTRS = {
    "translation": ("translateX", "translateY", "translateZ"),
    "rotation": ("rotateX", "rotateY", "rotateZ"),
    "scale": ("scaleX", "scaleY", "scaleZ"),
}
TANGENTS = {
    "LINEAR": oma.MFnAnimCurve.kTangentLinear,
    "STEP": oma.MFnAnimCurve.kTangentStep,
    "CUBICSPLINE": oma.MFnAnimCurve.kTangentClamped,
}


def _read_sampler(doc, sampler):
    times = list(doc.read_accessor(sampler["input"]))
    values = list(doc.read_accessor(sampler["output"]))
    interpolation = sampler.get("interpolation", "LINEAR")
    if interpolation == "CUBICSPLINE":
        values = values[1::3]  # keep the value, drop in/out tangents
    count = min(len(times), len(values))
    return times[:count], values[:count], interpolation


def _rotation_curves(quats):
    curves = ([], [], [])
    previous = None
    for x, y, z, w in quats:
        quat = om.MQuaternion(x, y, z, w).normal()
        euler = quat.asEulerRotation()
        if previous is not None:
            euler = euler.closestSolution(previous)  # keep curves continuous (no 360 flips)
        previous = euler
        curves[0].append(euler.x)
        curves[1].append(euler.y)
        curves[2].append(euler.z)
    return curves


def _component_curves(path, values, scale):
    if path == "rotation":
        return _rotation_curves(values)
    factor = scale if path == "translation" else 1.0
    return tuple([v[i] * factor for v in values] for i in range(3))


def _curve_for(plug):
    fn = oma.MFnAnimCurve()
    if plug.isDestination:
        source = plug.source().node()
        if source.hasFn(om.MFn.kAnimCurve):
            fn.setObject(source)
            return fn
    fn.create(plug)
    return fn


def _key(node_obj, attr, seconds, values, tangent):
    plug = om.MFnDependencyNode(node_obj).findPlug(attr, False)
    times = om.MTimeArray([om.MTime(t, om.MTime.kSeconds) for t in seconds])
    _curve_for(plug).addKeys(times, om.MDoubleArray(values), tangent, tangent, True)


def _clip_start(doc, anim):
    starts = []
    for sampler in anim.get("samplers", []):
        times = doc.read_accessor(sampler["input"])
        if len(times):
            starts.append(times[0])
    return min(starts) if starts else 0.0


def import_animations(doc, node_objs, options, log):
    """Key all supported channels. Returns (start_sec, end_sec, clips) or None."""
    animations = doc.items("animations")
    if options.animation == "none" or not animations:
        return None
    selected = animations[:1] if options.animation == "first" else animations
    frame = 1.0 / om.MTime(1.0, om.MTime.kSeconds).asUnits(om.MTime.uiUnit())
    clips, offset, skipped = [], None, set()

    for number, anim in enumerate(selected):
        shift = 0.0 if offset is None else offset - _clip_start(doc, anim)
        start, end = float("inf"), float("-inf")
        for channel in anim.get("channels", []):
            target = channel.get("target", {})
            node, path = target.get("node"), target.get("path")
            if path not in PATH_ATTRS or node not in node_objs:
                skipped.add(path)
                continue
            times, values, interpolation = _read_sampler(doc, anim["samplers"][channel["sampler"]])
            if not times:
                continue
            if path == "rotation" and interpolation != "STEP":
                times, values = densify_rotation_keys(times, values)
            seconds = [t + shift for t in times]
            start, end = min(start, seconds[0]), max(end, seconds[-1])
            tangent = TANGENTS.get(interpolation, TANGENTS["LINEAR"])
            for attr, curve in zip(PATH_ATTRS[path], _component_curves(path, values, options.scale)):
                _key(node_objs[node], attr, seconds, curve, tangent)
        if start == float("inf"):
            continue
        clips.append((anim.get("name") or "animation%d" % number, start, end))
        offset = end + frame

    if skipped - {None}:
        log("Note: skipped animation channels: %s (morph-target weights are not supported)."
            % ", ".join(sorted(p for p in skipped if p)))
    if not clips:
        return None
    if options.animation == "first" and len(animations) > 1:
        log("Imported the first of %d animations. Choose 'All clips' to import every clip." % len(animations))
    return clips[0][1], clips[-1][2], clips
