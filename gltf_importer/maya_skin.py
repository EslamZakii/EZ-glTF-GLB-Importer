"""glTF skins -> Maya skinCluster with exact inverse bind matrices and weights."""
import maya.api.OpenMaya as om
import maya.api.OpenMayaAnim as oma
from maya import cmds

IDENTITY = (1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0)


def _scaled(matrix, scale):
    # glTF stores column-major matrices; read row-major they are Maya's row-vector
    # matrices, with the translation in elements 12-14.
    values = [float(v) for v in matrix]
    values[12] *= scale
    values[13] *= scale
    values[14] *= scale
    return values


def _dag(path):
    sel = om.MSelectionList()
    sel.add(path)
    return sel.getDagPath(0)


def _weight_array(vertex_weights, slots, n_influences):
    weights = [0.0] * (len(vertex_weights) * n_influences)
    for vertex, joint_weights in enumerate(vertex_weights):
        row = vertex * n_influences
        usable = {j: w for j, w in joint_weights.items() if 0 <= j < len(slots)}
        total = sum(usable.values())
        if total <= 0.0:
            weights[row + slots[0]] = 1.0  # unweighted vertex: follow the first joint
            continue
        for joint, weight in usable.items():
            weights[row + slots[joint]] += weight / total
    return weights


def bind_skin(doc, skin_index, transform_path, shape_path, data, joint_paths, scale, log):
    """Bind ``shape_path`` to the skin's joints. Returns the skinCluster name or None."""
    skin = doc.items("skins")[skin_index]
    joint_nodes = skin.get("joints", [])
    joints = [joint_paths.get(index) for index in joint_nodes]
    if not joints or None in joints:
        log("Warning: skin %d references joints that were not created; mesh left unskinned." % skin_index)
        return None
    if data.vertex_weights is None:
        log("Warning: skinned mesh %s has no JOINTS_0/WEIGHTS_0; mesh left unskinned." % transform_path)
        return None

    if "inverseBindMatrices" in skin:
        ibms = doc.read_accessor(skin["inverseBindMatrices"])
    else:
        ibms = [IDENTITY] * len(joints)
    max_influences = max([len(w) for w in data.vertex_weights] + [1])

    skin_cluster = cmds.skinCluster(
        joints + [transform_path],
        toSelectedBones=True,
        bindMethod=0,
        skinMethod=0,
        normalizeWeights=0,  # weights are set explicitly below, already normalized
        maximumInfluences=max(1, min(max_influences, len(joints))),
        obeyMaxInfluences=False,
        name=transform_path.split("|")[-1] + "_skinCluster",
    )[0]

    sel = om.MSelectionList()
    sel.add(skin_cluster)
    fn_skin = oma.MFnSkinCluster(sel.getDependNode(0))
    influences = fn_skin.influenceObjects()
    position = {influences[i].fullPathName(): i for i in range(len(influences))}
    slots = []
    for joint_path, ibm in zip(joints, ibms):
        dag = _dag(joint_path)
        slots.append(position[dag.fullPathName()])
        logical = fn_skin.indexForInfluenceObject(dag)
        cmds.setAttr("%s.bindPreMatrix[%d]" % (skin_cluster, logical), _scaled(ibm, scale), type="matrix")

    component = om.MFnSingleIndexedComponent()
    vertices = component.create(om.MFn.kMeshVertComponent)
    component.setCompleteData(len(data.vertex_weights))
    fn_skin.setWeights(
        _dag(shape_path),
        vertices,
        om.MIntArray(list(range(len(influences)))),
        om.MDoubleArray(_weight_array(data.vertex_weights, slots, len(influences))),
        False,
    )
    cmds.setAttr(skin_cluster + ".normalizeWeights", 1)  # interactive, for later painting
    # Skinned points are already in world space: stop the mesh from inheriting the root
    # group's transform, so moving the root group moves the character without double transforms.
    cmds.setAttr(transform_path + ".inheritsTransform", False)
    return skin_cluster
