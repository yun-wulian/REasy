import re
lazy from file_handlers.uvar.uvar_handler import UvarHandler
lazy from file_handlers.rsz.rsz_handler import RszHandler
lazy from file_handlers.msg.msg_handler import MsgHandler
lazy from file_handlers.cfil.cfil_handler import CfilHandler
lazy from file_handlers.motbank.motbank_handler import MotbankHandler
lazy from file_handlers.mcambank.mcambank_handler import McambankHandler
lazy from file_handlers.mdf.mdf_handler import MdfHandler
lazy from file_handlers.tex.tex_handler import TexHandler
lazy from file_handlers.tex.dds_handler import DdsHandler
lazy from file_handlers.mesh.mesh_handler import MeshHandler
lazy from file_handlers.stmesh.stmesh_handler import StmeshHandler
lazy from file_handlers.sdftex.sdftex_handler import SdfTexHandler
lazy from file_handlers.sdf.sdf_handler import SdfHandler
lazy from file_handlers.sound.sound_handler import SoundHandler
lazy from file_handlers.clip.clip_handler import ClipHandler
lazy from file_handlers.bhvt.bhvt_handler import BhvtHandler
lazy from file_handlers.fchar.fchar_handler import FcharHandler
lazy from file_handlers.motion.motion_handler import MotionHandler
lazy from file_handlers.jcns.jcns_handler import JcnsHandler
lazy from file_handlers.skeleton.skeleton_handler import SkeletonHandler
lazy from file_handlers.maba.maba_handler import MabaHandler
lazy from file_handlers.uvs.uvs_handler import UvsHandler
lazy from file_handlers.htex.htex_handler import HtexHandler
lazy from file_handlers.gui.gui_handler import GuiHandler
lazy from file_handlers.gcf.gcf_handler import GcfHandler
lazy from file_handlers.gcp.gcp_handler import GcpHandler
lazy from file_handlers.efcsv.efcsv_handler import EfcsvHandler
lazy from file_handlers.ift.ift_handler import IftHandler
lazy from file_handlers.oft.oft_handler import OftHandler
lazy from file_handlers.rcol.rcol_handler import RcolHandler
lazy from file_handlers.fol.fol_handler import FolHandler
lazy from file_handlers.rtex.rtex_handler import RtexHandler
lazy from file_handlers.efx.efx_handler import EfxHandler
lazy from file_handlers.efx.effect_handler import EfxHandler as EffectEditorHandler
lazy from file_handlers.efx.rules import supported_versions as effect_versions
lazy from file_handlers.motion.motlist_handler import MotListHandler
lazy from file_handlers.motion.rules import list_versions
lazy from file_handlers.motfsm.motfsm_handler import MotfsmHandler
lazy from utils.resource_file_utils import resource_version_from_path
lazy from file_handlers.mmtr.mmtr_handler import MmtrHandler
lazy from file_handlers.wel.wel_handler import WelHandler
lazy from file_handlers.mov.mov_handler import MovHandler
lazy from file_handlers.wcc.wcc_handler import WccHandler


def is_handler_type(handler, class_name: str) -> bool:
    return any(cls.__name__ == class_name for cls in type(handler).__mro__)


def _handler_classes():
    yield UvarHandler
    yield RszHandler
    yield MsgHandler
    yield CfilHandler
    yield MotbankHandler
    yield McambankHandler
    yield MdfHandler
    yield TexHandler
    yield DdsHandler
    yield MeshHandler
    yield StmeshHandler
    yield SdfTexHandler
    yield SdfHandler
    yield SoundHandler
    yield ClipHandler
    yield BhvtHandler
    yield FcharHandler
    yield MotionHandler
    yield JcnsHandler
    yield SkeletonHandler
    yield MabaHandler
    yield UvsHandler
    yield HtexHandler
    yield GuiHandler
    yield GcfHandler
    yield GcpHandler
    yield IftHandler
    yield OftHandler
    yield RcolHandler
    yield FolHandler
    yield RtexHandler


def hunter_editor_pair(data, settings):
    """Return the visual and game-specific editors for shared, identifiable formats."""
    if len(data) < 8:
        return None
    version = int.from_bytes(data[:4], "little")
    if data[4:8] == b"mlst" and version in (528, 992):
        return MotionHandler, MotListHandler
    if version == 43 and data[4:8] == b"mfs2" and settings and settings.get("rcol_json_path"):
        from utils.rsz_game import infer_registry_game
        if (infer_registry_game(settings["rcol_json_path"]) or settings.get("game_version")) == "MHRise":
            return BhvtHandler, MotfsmHandler
    return None


def get_handler_for_data(data: bytes, filename: str = "", *, settings=None):
    return handler_class_for_data(data, filename, settings=settings)()


def handler_class_for_data(data: bytes, filename: str = "", *, settings=None):
    """Use the same routing for inspection and for opening a document."""
    fn = filename.lower()
    settings = settings or {}
    if EfxHandler.can_handle(data):
        if EffectEditorHandler.can_handle(data) and resource_version_from_path(fn, "efx") in effect_versions():
            return EffectEditorHandler
        return EfxHandler
    if data[:4] == b"LMT\0":
        return MotListHandler
    pair = hunter_editor_pair(data, settings)
    if pair:
        visual, dedicated = pair
        return dedicated if settings.get("hunter_motion_editor", True) else visual
    if data[4:8] == b"mlst":
        version = int.from_bytes(data[:4], "little")
        if version not in list_versions():
            return MotListHandler
    if data[4:8] == b"mfs2" and MotfsmHandler.can_handle(data):
        from utils.rsz_game import infer_registry_game
        version = int.from_bytes(data[:4], "little")
        game = infer_registry_game(settings.get("rcol_json_path") or "") or settings.get("game_version")
        if version == 43 and game in ("MHWilds", "RE4", "SF6"):
            return BhvtHandler
        if version not in (30, 31, 36, 42, 45):
            return MotfsmHandler
    if re.search(r"\.mmtr\.\d+(?:\.[^.]+)*$", fn):
        return MmtrHandler
    if re.search(r"\.wel\.\d+(?:\.[^.]+)*$", fn):
        return WelHandler
    if re.search(r"\.mov\.\d+(?:\.[^.]+)*$", fn):
        return MovHandler
    if re.search(r"\.efcsv\.\d+(?:\.[^.]+)*$", fn):
        return EfcsvHandler
    if re.search(r"\.(?:wcc|wcp|wcst|wgs|wss|wcsw|wcss|wcsa|wcsf|wcbk|wcggp|wcgp|wcja|wcjm|wcjmv|wcjr|wcmo|wcms|wcmsw"
                 r"|wcmts|wcr|wcrb|wcrd|wcswn|wcta|wcv|amix|swms|wfa|wms|wpi|wtos|wtot)(?:\.\d+)?(?:\.[^.]+)*$", fn):
        return WccHandler
    for handler_class in _handler_classes():
        if handler_class.can_handle(data):
            return handler_class
    raise ValueError("Unsupported file type")
