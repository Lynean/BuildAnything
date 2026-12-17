"""Live Altium Designer MCP Bridge (X2.EXE RunScript RPC + SchServer/PCBServer Auto-Generators).

Talks directly to an already-open Altium Designer (AD22-AD26+) via X2.EXE single-instance
`-RScriptingSystem:RunScript(...)` IPC with structured JSON-over-file responses.
"""
from __future__ import annotations

import glob
import json
import os
import subprocess
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any

from fastmcp import FastMCP

mcp = FastMCP("altium-designer-mcp")

BRIDGE_DIR = Path(__file__).resolve().parent
RPC_DIR = BRIDGE_DIR / "rpc"
MAX_SCAN_ENTRIES = 1000

TRUST_POLICY = (
    "Live Altium Designer bridge executes DelphiScript procedures inside your open Altium "
    "Designer X2.EXE process via -RScriptingSystem:RunScript and exchanges structured JSON "
    "responses via the local bridge rpc/ directory."
)


# ---------------------------------------------------------------------------
# Altium X2.EXE discovery & live RunScript RPC
# ---------------------------------------------------------------------------

def _find_running_x2() -> dict[str, Any] | None:
    try:
        out = subprocess.check_output(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "Get-Process -Name X2 -ErrorAction SilentlyContinue | Select-Object -First 1 Id,Path | ConvertTo-Json -Compress",
            ],
            text=True,
            timeout=5,
            stderr=subprocess.DEVNULL,
        ).strip()
        if out:
            data = json.loads(out)
            if isinstance(data, dict) and data.get("Path"):
                return {"pid": data.get("Id"), "path": data["Path"]}
    except Exception:
        pass
    return None


def _find_x2_exe() -> tuple[Path | None, int | None]:
    env_path = os.environ.get("ALTIUM_X2_PATH", "").strip()
    running = _find_running_x2()
    if running and running.get("path") and Path(running["path"]).is_file():
        return Path(running["path"]), running.get("pid")
    if env_path and Path(env_path).is_file():
        return Path(env_path), None
    candidates = sorted(
        glob.glob(r"C:\Program Files\Altium\AD*\X2.EXE"),
        reverse=True,
    )
    for c in candidates:
        p = Path(c)
        if p.is_file():
            return p, None
    return None, None


def _ps_str(value: Any) -> str:
    s = str(value if value is not None else "")
    s = s.replace("\r", " ").replace("\n", " ").replace("'", "''")
    return s


def _json_escape_pascal(s: str) -> str:
    return (
        s.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\r", " ")
        .replace("\n", " ")
    )


def _dispatch_prjscr(
    prjscr_path: Path,
    unit_and_proc: str,
    response_path: Path,
    timeout_s: float = 35.0,
) -> dict[str, Any]:
    x2, pid = _find_x2_exe()
    if not x2:
        return {
            "ok": False,
            "error": "Altium Designer X2.EXE not found. Install Altium or set ALTIUM_X2_PATH.",
        }
    response_path.unlink(missing_ok=True)
    # CRITICAL on Windows: pass a raw command string so CreateProcessW does NOT
    # escape inner double quotes as \", which Altium's CLI parser rejects.
    cmd_str = (
        f'"{x2}" -RScriptingSystem:RunScript('
        f'ProjectName="{prjscr_path.resolve()}"|ProcName="{unit_and_proc}")'
    )
    t0 = time.time()
    subprocess.Popen(cmd_str)

    deadline = t0 + max(5.0, float(timeout_s))
    while time.time() < deadline:
        if response_path.exists() and response_path.stat().st_size > 0:
            time.sleep(0.15)  # allow TStringList.SaveToFile flush
            raw = response_path.read_text(encoding="utf-8-sig", errors="replace").strip()
            elapsed = round(time.time() - t0, 2)
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    parsed.setdefault("elapsed_s", elapsed)
                    parsed.setdefault("x2_path", str(x2))
                    parsed.setdefault("pid", pid)
                    return parsed
            except Exception:
                pass
            return {
                "ok": raw.startswith("OK"),
                "raw": raw,
                "elapsed_s": elapsed,
                "x2_path": str(x2),
                "pid": pid,
            }
        time.sleep(0.25)

    return {
        "ok": False,
        "error": f"Timed out after {timeout_s:.1f}s waiting for Altium Designer response. Ensure Altium Designer has no modal dialog open.",
        "command": cmd_str,
        "x2_path": str(x2),
        "pid": pid,
    }


def _write_prjscr(pas_path: Path, prjscr_path: Path) -> None:
    prjscr_path.write_text(
        "[Design]\n"
        "Version=1.0\n\n"
        "[Document1]\n"
        f"DocumentPath={pas_path.name}\n",
        encoding="utf-8",
    )


# ---------------------------------------------------------------------------
# DelphiScript Generators (SchServer Auto-Wirer + PCBServer Auto-Layout)
# ---------------------------------------------------------------------------

def _generate_schematic_delphi(
    spec: dict[str, Any],
    output_sch_path: str,
    response_path: Path,
    proc_name: str = "BuildSchematicFromSpec",
) -> str:
    """Emit a self-contained Altium SchServer DelphiScript (top-level helpers only;
    no nested procedures) that creates, populates, wires, labels, and saves a .SchDoc
    directly inside live Altium Designer.
    """
    power_rails = {str(p).upper() for p in spec.get("power_rails", ["GND", "VDD_3V3", "3V3", "5V", "VBUS_5V", "VCC"])}
    title = _ps_str(spec.get("title", "BuildAnything Schematic"))
    sheet_note = _ps_str(spec.get("sheet_note", "Generated live via altium-designer-mcp"))
    out_sch = _ps_str(str(Path(output_sch_path).resolve()))
    resp_p = _ps_str(str(response_path.resolve()))

    lines: list[str] = [
        "{ Auto-generated Altium SchServer DelphiScript by altium-designer-mcp }",
        "Procedure _SchWriteResp(RespPath, Payload : String);",
        "Var",
        "    SL : TStringList;",
        "Begin",
        "    SL := TStringList.Create;",
        "    Try",
        "        SL.Add(Payload);",
        "        SL.SaveToFile(RespPath);",
        "    Finally",
        "        SL.Free;",
        "    End;",
        "End;",
        "",
        "Procedure _SchAddParam(C : ISch_Component; PName, PVal : String; PX, PY : Integer; ShowIt : Boolean);",
        "Var",
        "    Param : ISch_Parameter;",
        "Begin",
        "    Param := SchServer.SchObjectFactory(eParameter, eCreate_Default);",
        "    Param.Name := PName;",
        "    Param.Text := PVal;",
        "    Param.Location := Point(MilsToCoord(PX), MilsToCoord(PY));",
        "    Param.IsHidden := Not ShowIt;",
        "    C.AddSchObject(Param);",
        "    SchServer.RobotManager.SendMessage(C.I_ObjectAddress, c_BroadCast, SCHM_PrimitiveRegistration, Param.I_ObjectAddress);",
        "End;",
        "",
        "Procedure _SchAddPin(C : ISch_Component; PNum, PName : String; PX, PY : Integer; IsRight : Boolean);",
        "Var",
        "    Pin : ISch_Pin;",
        "Begin",
        "    Pin := SchServer.SchObjectFactory(ePin, eCreate_Default);",
        "    Pin.Location := Point(MilsToCoord(PX), MilsToCoord(PY));",
        "    Pin.PinLength := MilsToCoord(200);",
        "    If IsRight Then Pin.Orientation := eRotate0 Else Pin.Orientation := eRotate180;",
        "    Pin.Designator := PNum;",
        "    Pin.Name := PName;",
        "    Pin.ShowName := True;",
        "    Pin.ShowDesignator := True;",
        "    Pin.OwnerPartId := C.CurrentPartID;",
        "    Pin.OwnerPartDisplayMode := C.DisplayMode;",
        "    C.AddSchObject(Pin);",
        "    SchServer.RobotManager.SendMessage(C.I_ObjectAddress, c_BroadCast, SCHM_PrimitiveRegistration, Pin.I_ObjectAddress);",
        "End;",
        "",
        "Procedure _SchAddWire(SchDoc : ISch_Document; X1, Y1, X2, Y2 : Integer);",
        "Var",
        "    Wire : ISch_Wire;",
        "Begin",
        "    Wire := SchServer.SchObjectFactory(eWire, eCreate_Default);",
        "    Wire.Location := Point(MilsToCoord(X1), MilsToCoord(Y1));",
        "    Wire.SetState_VerticesCount(2);",
        "    Wire.SetState_Vertex(1, Point(MilsToCoord(X1), MilsToCoord(Y1)));",
        "    Wire.SetState_Vertex(2, Point(MilsToCoord(X2), MilsToCoord(Y2)));",
        "    SchDoc.RegisterSchObjectInContainer(Wire);",
        "    SchServer.RobotManager.SendMessage(SchDoc.I_ObjectAddress, c_BroadCast, SCHM_PrimitiveRegistration, Wire.I_ObjectAddress);",
        "End;",
        "",
        "Procedure _SchAddNet(SchDoc : ISch_Document; Txt : String; NX, NY : Integer);",
        "Var",
        "    NetLbl : ISch_NetLabel;",
        "Begin",
        "    NetLbl := SchServer.SchObjectFactory(eNetLabel, eCreate_Default);",
        "    NetLbl.Text := Txt;",
        "    NetLbl.Location := Point(MilsToCoord(NX), MilsToCoord(NY));",
        "    NetLbl.Orientation := eRotate0;",
        "    SchDoc.RegisterSchObjectInContainer(NetLbl);",
        "    SchServer.RobotManager.SendMessage(SchDoc.I_ObjectAddress, c_BroadCast, SCHM_PrimitiveRegistration, NetLbl.I_ObjectAddress);",
        "End;",
        "",
        "Procedure _SchAddPower(SchDoc : ISch_Document; Txt : String; PX, PY : Integer; IsGnd : Boolean);",
        "Var",
        "    Pwr : ISch_PowerObject;",
        "Begin",
        "    Pwr := SchServer.SchObjectFactory(ePowerObject, eCreate_Default);",
        "    Pwr.Text := Txt;",
        "    Pwr.Location := Point(MilsToCoord(PX), MilsToCoord(PY));",
        "    If IsGnd Then",
        "    Begin",
        "        Pwr.Style := ePowerGndPower;",
        "        Pwr.Orientation := eRotate270;",
        "    End",
        "    Else",
        "    Begin",
        "        Pwr.Style := ePowerBar;",
        "        Pwr.Orientation := eRotate90;",
        "    End;",
        "    Pwr.ShowNetName := True;",
        "    SchDoc.RegisterSchObjectInContainer(Pwr);",
        "    SchServer.RobotManager.SendMessage(SchDoc.I_ObjectAddress, c_BroadCast, SCHM_PrimitiveRegistration, Pwr.I_ObjectAddress);",
        "End;",
        "",
        f"Procedure {proc_name};",
        "Var",
        "    Doc        : IServerDocument;",
        "    SchDoc     : ISch_Document;",
        "    Comp       : ISch_Component;",
        "    SchImp     : ISch_Implementation;",
        "    Rect       : ISch_Rectangle;",
        "    TitleLbl   : ISch_Label;",
        "    StepName   : String;",
        "    OutPath    : String;",
        "    RespPath   : String;",
        "    NComp, NPin, NWire, NLbl, NPwr : Integer;",
        "Begin",
        "    NComp := 0; NPin := 0; NWire := 0; NLbl := 0; NPwr := 0;",
        "    StepName := 'init';",
        f"    OutPath := '{out_sch}';",
        f"    RespPath := '{resp_p}';",
        "    Try",
        "        StepName := 'start_sch_server';",
        "        If Client = Nil Then",
        "        Begin",
        "            _SchWriteResp(RespPath, '{\"ok\":false,\"error\":\"Client is Nil\",\"step\":\"init\"}');",
        "            Exit;",
        "        End;",
        "        Client.StartServer('SCH');",
        "        StepName := 'create_doc';",
        "        Doc := Client.OpenNewDocument('SCH', 'Signet_MainSch', OutPath, False);",
        "        If Doc = Nil Then Doc := Client.CreateNewDocumentFromDocumentKind('SCH');",
        "        If Doc = Nil Then",
        "        Begin",
        "            _SchWriteResp(RespPath, '{\"ok\":false,\"error\":\"Failed to create SCH document\",\"step\":\"create_doc\"}');",
        "            Exit;",
        "        End;",
        "        Client.ShowDocument(Doc);",
        "        SchDoc := SchServer.GetCurrentSchDocument;",
        "        If SchDoc = Nil Then",
        "        Begin",
        "            _SchWriteResp(RespPath, '{\"ok\":false,\"error\":\"GetCurrentSchDocument returned Nil\",\"step\":\"get_doc\"}');",
        "            Exit;",
        "        End;",
        "",
        "        StepName := 'preprocess';",
        "        SchServer.ProcessControl.PreProcess(SchDoc, '');",
        "",
        "        { Sheet Banner }",
        "        StepName := 'banner';",
        "        TitleLbl := SchServer.SchObjectFactory(eLabel, eCreate_Default);",
        f"        TitleLbl.Text := '{title}  |  {sheet_note}';",
        "        TitleLbl.Location := Point(MilsToCoord(400), MilsToCoord(7600));",
        "        SchDoc.RegisterSchObjectInContainer(TitleLbl);",
        "        SchServer.RobotManager.SendMessage(SchDoc.I_ObjectAddress, c_BroadCast, SCHM_PrimitiveRegistration, TitleLbl.I_ObjectAddress);",
    ]

    for comp in spec.get("components", []):
        des = _ps_str(comp.get("designator", "U?"))
        comment = _ps_str(comp.get("comment", comp.get("mpn", "")))
        mpn = _ps_str(comp.get("mpn", ""))
        fp = _ps_str(comp.get("footprint", ""))
        desc = _ps_str(comp.get("description", ""))
        x = int(comp.get("x_mil", 1000))
        y = int(comp.get("y_mil", 1000))
        w = int(comp.get("width_mil", 1100))
        left_pins = list(comp.get("left_pins", []))
        right_pins = list(comp.get("right_pins", []))
        pin_rows = max(len(left_pins), len(right_pins), 2)
        h = max(400, (pin_rows + 1) * 150)

        lines.extend([
            f"        StepName := 'comp_{des}';",
            "        Comp := SchServer.SchObjectFactory(eSchComponent, eCreate_Default);",
            "        Comp.CurrentPartID := 1;",
            "        Comp.DisplayMode := 0;",
            f"        Comp.Location := Point(MilsToCoord({x}), MilsToCoord({y}));",
            f"        Comp.LibReference := '{mpn or comment or des}';",
            f"        Comp.ComponentDescription := '{desc or comment}';",
            f"        Comp.Designator.Text := '{des}';",
            f"        Comp.Designator.Location := Point(MilsToCoord({x}), MilsToCoord({y + h + 60}));",
            f"        Comp.Comment.Text := '{comment}';",
            f"        Comp.Comment.Location := Point(MilsToCoord({x}), MilsToCoord({y - 120}));",
            "        Rect := SchServer.SchObjectFactory(eRectangle, eCreate_Default);",
            f"        Rect.Location := Point(MilsToCoord({x}), MilsToCoord({y}));",
            f"        Rect.Corner := Point(MilsToCoord({x + w}), MilsToCoord({y + h}));",
            "        Rect.Color := $00000080;",
            "        Rect.AreaColor := $00B0FFFF;",
            "        Rect.IsSolid := True;",
            "        Rect.LineWidth := eMedium;",
            "        Rect.OwnerPartId := Comp.CurrentPartID;",
            "        Rect.OwnerPartDisplayMode := Comp.DisplayMode;",
            "        Comp.AddSchObject(Rect);",
            "        SchServer.RobotManager.SendMessage(Comp.I_ObjectAddress, c_BroadCast, SCHM_PrimitiveRegistration, Rect.I_ObjectAddress);",
        ])
        if mpn:
            lines.append(f"        _SchAddParam(Comp, 'MPN', '{mpn}', {x}, {y - 220}, False);")
        if fp:
            lines.extend([
                f"        _SchAddParam(Comp, 'Footprint', '{fp}', {x}, {y - 300}, False);",
                "        SchImp := Comp.AddSchImplementation;",
                f"        SchImp.ModelName := '{fp}';",
                "        SchImp.ModelType := 'PCBLIB';",
                "        SchImp.IsCurrent := True;",
            ])

        wire_cmds: list[str] = []
        for idx, p in enumerate(left_pins):
            py = y + h - 150 - idx * 150
            pnum = _ps_str(p.get("num", str(idx + 1)))
            pname = _ps_str(p.get("name", pnum))
            net = str(p.get("net", "")).strip()
            lines.append(f"        _SchAddPin(Comp, '{pnum}', '{pname}', {x}, {py}, False); Inc(NPin);")
            if net:
                px_tip = x - 200
                px_end = px_tip - 350
                wire_cmds.append(f"        _SchAddWire(SchDoc, {px_tip}, {py}, {px_end}, {py}); Inc(NWire);")
                if net.upper() in power_rails:
                    is_gnd = "True" if net.upper() == "GND" else "False"
                    wire_cmds.append(f"        _SchAddPower(SchDoc, '{_ps_str(net)}', {px_end}, {py}, {is_gnd}); Inc(NPwr);")
                else:
                    wire_cmds.append(f"        _SchAddNet(SchDoc, '{_ps_str(net)}', {px_end + 30}, {py}); Inc(NLbl);")

        for idx, p in enumerate(right_pins):
            py = y + h - 150 - idx * 150
            pnum = _ps_str(p.get("num", str(idx + 1)))
            pname = _ps_str(p.get("name", pnum))
            net = str(p.get("net", "")).strip()
            lines.append(f"        _SchAddPin(Comp, '{pnum}', '{pname}', {x + w}, {py}, True); Inc(NPin);")
            if net:
                px_tip = x + w + 200
                px_end = px_tip + 350
                wire_cmds.append(f"        _SchAddWire(SchDoc, {px_tip}, {py}, {px_end}, {py}); Inc(NWire);")
                if net.upper() in power_rails:
                    is_gnd = "True" if net.upper() == "GND" else "False"
                    wire_cmds.append(f"        _SchAddPower(SchDoc, '{_ps_str(net)}', {px_end}, {py}, {is_gnd}); Inc(NPwr);")
                else:
                    wire_cmds.append(f"        _SchAddNet(SchDoc, '{_ps_str(net)}', {px_tip + 40}, {py}); Inc(NLbl);")

        lines.extend([
            "        SchDoc.RegisterSchObjectInContainer(Comp);",
            "        SchServer.RobotManager.SendMessage(SchDoc.I_ObjectAddress, c_BroadCast, SCHM_PrimitiveRegistration, Comp.I_ObjectAddress);",
            "        Inc(NComp);",
        ])
        lines.extend(wire_cmds)

    for dw in spec.get("direct_wires", []):
        if isinstance(dw, (list, tuple)) and len(dw) >= 2:
            for k in range(len(dw) - 1):
                x1, y1 = int(dw[k][0]), int(dw[k][1])
                x2, y2 = int(dw[k + 1][0]), int(dw[k + 1][1])
                lines.append(f"        _SchAddWire(SchDoc, {x1}, {y1}, {x2}, {y2}); Inc(NWire);")

    out_escaped = _json_escape_pascal(str(Path(output_sch_path).resolve()))
    lines.extend([
        "        StepName := 'postprocess';",
        "        SchServer.ProcessControl.PostProcess(SchDoc, '');",
        "        SchDoc.GraphicallyInvalidate;",
        "        StepName := 'save_doc';",
        "        Doc.DoSafeChangeFileNameAndSave(OutPath, '');",
        "        Doc.DoFileSave('');",
        "        StepName := 'zoom';",
        "        Client.SendMessage('SCH:Zoom', 'Action=All', 255, Client.CurrentView);",
        "        StepName := 'done';",
        f"        _SchWriteResp(RespPath, '{{\"ok\":true,\"doc\":\"{out_escaped}\",\"components\":' + IntToStr(NComp) + ',\"pins\":' + IntToStr(NPin) + ',\"wires\":' + IntToStr(NWire) + ',\"net_labels\":' + IntToStr(NLbl) + ',\"power_ports\":' + IntToStr(NPwr) + ',\"step\":\"done\"}}');",
        "    Except",
        "        _SchWriteResp(RespPath, '{\"ok\":false,\"error\":\"Exception during Altium SchServer execution\",\"step\":\"' + StepName + '\"}');",
        "    End;",
        "End;",
        "",
    ])
    return "\n".join(lines)


def _generate_pcb_delphi(
    spec: dict[str, Any],
    output_pcb_path: str,
    response_path: Path,
    proc_name: str = "BuildPCBFromSpec",
) -> str:
    """Emit a self-contained Altium PCBServer DelphiScript (top-level helpers only;
    no nested procedures) that creates, lays out, and saves a .PcbDoc live in Altium.
    """
    w_mm = float(spec.get("width_mm", 116.0))
    h_mm = float(spec.get("height_mm", 116.0))
    ox = float(spec.get("origin_x_mm", 100.0))
    oy = float(spec.get("origin_y_mm", 100.0))
    out_pcb = _ps_str(str(Path(output_pcb_path).resolve()))
    resp_p = _ps_str(str(response_path.resolve()))

    lines: list[str] = [
        "{ Auto-generated Altium PCBServer DelphiScript by altium-designer-mcp }",
        "Procedure _PcbWriteResp(RespPath, Payload : String);",
        "Var",
        "    SL : TStringList;",
        "Begin",
        "    SL := TStringList.Create;",
        "    Try",
        "        SL.Add(Payload);",
        "        SL.SaveToFile(RespPath);",
        "    Finally",
        "        SL.Free;",
        "    End;",
        "End;",
        "",
        "Procedure _PcbAddTrack(Board : IPCB_Board; Layer : TLayer; X1, Y1, X2, Y2, WidthMM : Double);",
        "Var",
        "    Track : IPCB_Track;",
        "Begin",
        "    Track := PCBServer.PCBObjectFactory(eTrackObject, eNoDimension, eCreate_Default);",
        "    Track.Layer := Layer;",
        "    Track.Width := MMsToCoord(WidthMM);",
        "    Track.X1 := MMsToCoord(X1); Track.Y1 := MMsToCoord(Y1);",
        "    Track.X2 := MMsToCoord(X2); Track.Y2 := MMsToCoord(Y2);",
        "    Board.AddPCBObject(Track);",
        "End;",
        "",
        "Procedure _PcbDrawBox(Board : IPCB_Board; Layer : TLayer; X0, Y0, X1, Y1, W : Double);",
        "Begin",
        "    _PcbAddTrack(Board, Layer, X0, Y0, X1, Y0, W);",
        "    _PcbAddTrack(Board, Layer, X1, Y0, X1, Y1, W);",
        "    _PcbAddTrack(Board, Layer, X1, Y1, X0, Y1, W);",
        "    _PcbAddTrack(Board, Layer, X0, Y1, X0, Y0, W);",
        "End;",
        "",
        "Procedure _PcbAddHole(Board : IPCB_Board; CX, CY, HoleMM, PadMM : Double; NameStr : String);",
        "Var",
        "    Pad : IPCB_Pad;",
        "Begin",
        "    Pad := PCBServer.PCBObjectFactory(ePadObject, eNoDimension, eCreate_Default);",
        "    Pad.Layer := eMultiLayer; Pad.Mode := ePadMode_Simple; Pad.TopShape := eRounded;",
        "    Pad.TopXSize := MMsToCoord(PadMM); Pad.TopYSize := MMsToCoord(PadMM);",
        "    Pad.HoleSize := MMsToCoord(HoleMM); Pad.Plated := True;",
        "    Pad.X := MMsToCoord(CX); Pad.Y := MMsToCoord(CY); Pad.Name := NameStr;",
        "    Board.AddPCBObject(Pad);",
        "End;",
        "",
        "Procedure _PcbAddLabel(Board : IPCB_Board; Layer : TLayer; LX, LY : Double; Txt : String);",
        "Var",
        "    TextObj : IPCB_Text;",
        "Begin",
        "    TextObj := PCBServer.PCBObjectFactory(eTextObject, eNoDimension, eCreate_Default);",
        "    TextObj.Layer := Layer; TextObj.XLocation := MMsToCoord(LX); TextObj.YLocation := MMsToCoord(LY);",
        "    TextObj.Size := MMsToCoord(1.5); TextObj.Width := MMsToCoord(0.2); TextObj.Text := Txt;",
        "    Board.AddPCBObject(TextObj);",
        "End;",
        "",
        f"Procedure {proc_name};",
        "Var",
        "    Doc      : IServerDocument;",
        "    Board    : IPCB_Board;",
        "    StepName : String;",
        "    OutPath  : String;",
        "    RespPath : String;",
        "Begin",
        "    StepName := 'init';",
        f"    OutPath := '{out_pcb}';",
        f"    RespPath := '{resp_p}';",
        "    Try",
        "        Client.StartServer('PCB');",
        "        StepName := 'create_pcb';",
        "        Doc := Client.OpenNewDocument('PCB', 'HoloSylva_MainPCB', OutPath, False);",
        "        If Doc = Nil Then Doc := Client.CreateNewDocumentFromDocumentKind('PCB');",
        "        If Doc = Nil Then",
        "        Begin",
        "            _PcbWriteResp(RespPath, '{\"ok\":false,\"error\":\"Failed to create PCB document\",\"step\":\"create_pcb\"}');",
        "            Exit;",
        "        End;",
        "        Client.ShowDocument(Doc);",
        "        Board := PCBServer.GetCurrentPCBBoard;",
        "        If Board = Nil Then",
        "        Begin",
        "            _PcbWriteResp(RespPath, '{\"ok\":false,\"error\":\"GetCurrentPCBBoard returned Nil\",\"step\":\"get_board\"}');",
        "            Exit;",
        "        End;",
        "        PCBServer.PreProcess;",
        "        StepName := 'outline';",
        f"        _PcbDrawBox(Board, eMechanical1, {ox - w_mm/2:.3f}, {oy - h_mm/2:.3f}, {ox + w_mm/2:.3f}, {oy + h_mm/2:.3f}, 0.2);",
        f"        _PcbDrawBox(Board, eKeepOutLayer, {ox - w_mm/2 + 0.5:.3f}, {oy - h_mm/2 + 0.5:.3f}, {ox + w_mm/2 - 0.5:.3f}, {oy + h_mm/2 - 0.5:.3f}, 0.15);",
    ]

    for h in spec.get("mounting_holes", []):
        cx = ox + float(h["x_mm"])
        cy = oy + float(h["y_mm"])
        hd = float(h.get("hole_mm", 2.8))
        pd = float(h.get("pad_mm", 5.4))
        nm = _ps_str(h.get("name", "MH"))
        lines.append(f"        _PcbAddHole(Board, {cx:.3f}, {cy:.3f}, {hd:.3f}, {pd:.3f}, '{nm}');")

    layer_map = {
        "top_overlay": "eTopOverlay",
        "bottom_overlay": "eBottomOverlay",
        "mechanical1": "eMechanical1",
        "keepout": "eKeepOutLayer",
    }
    for z in spec.get("zones", []):
        lay = layer_map.get(str(z.get("layer", "top_overlay")).lower(), "eTopOverlay")
        x0 = ox + float(z["x0_mm"])
        y0 = oy + float(z["y0_mm"])
        x1 = ox + float(z["x1_mm"])
        y1 = oy + float(z["y1_mm"])
        lines.append(f"        _PcbDrawBox(Board, {lay}, {x0:.3f}, {y0:.3f}, {x1:.3f}, {y1:.3f}, 0.15);")
        if z.get("label"):
            lx = ox + float(z.get("label_x_mm", z["x0_mm"]))
            ly = oy + float(z.get("label_y_mm", float(z["y1_mm"]) + 1.5))
            lines.append(f"        _PcbAddLabel(Board, {lay}, {lx:.3f}, {ly:.3f}, '{_ps_str(z['label'])}');")

    for lbl in spec.get("labels", []):
        lay = layer_map.get(str(lbl.get("layer", "top_overlay")).lower(), "eTopOverlay")
        lx = ox + float(lbl["x_mm"])
        ly = oy + float(lbl["y_mm"])
        lines.append(f"        _PcbAddLabel(Board, {lay}, {lx:.3f}, {ly:.3f}, '{_ps_str(lbl['text'])}');")

    out_escaped = _json_escape_pascal(str(Path(output_pcb_path).resolve()))
    lines.extend([
        "        PCBServer.PostProcess;",
        "        StepName := 'save_pcb';",
        "        Doc.DoSafeChangeFileNameAndSave(OutPath, '');",
        "        Doc.DoFileSave('');",
        "        Client.SendMessage('PCB:Zoom', 'Action=All', 255, Client.CurrentView);",
        f"        _PcbWriteResp(RespPath, '{{\"ok\":true,\"doc\":\"{out_escaped}\",\"width_mm\":{w_mm:.2f},\"height_mm\":{h_mm:.2f},\"step\":\"done\"}}');",
        "    Except",
        "        _PcbWriteResp(RespPath, '{\"ok\":false,\"error\":\"Exception during Altium PCBServer execution\",\"step\":\"' + StepName + '\"}');",
        "    End;",
        "End;",
        "",
    ])
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Workspace inspection helpers (preserved for backwards compatibility)
# ---------------------------------------------------------------------------

def _parse_path(value: str) -> Path:
    if not isinstance(value, str) or not value or "\x00" in value:
        raise ValueError("A nonempty path without NUL characters is required")
    if value.startswith(("\\\\", "//")):
        raise ValueError("UNC and device paths are not allowed")
    path = Path(value)
    if ".." in path.parts:
        raise ValueError("Parent traversal is not allowed")
    return path


def _checked(root: Path, path: Path, missing_leaf: bool = False):
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("Path must be absolute without parent traversal")
    try:
        path.relative_to(root)
    except ValueError:
        raise ValueError("Path is outside the authorized root")
    current = Path(path.anchor)
    parts = path.parts[1:]
    st = current.lstat()
    for index, part in enumerate(parts):
        current = current / part
        try:
            st = current.lstat()
        except FileNotFoundError:
            if missing_leaf and index == len(parts) - 1:
                return None
            raise
        if (st.st_mode & 0o170000) == 0o120000 or getattr(st, "st_file_attributes", 0) & 0x400:
            raise ValueError("Symlinks and reparse points are not allowed: " + str(current))
    return st


def _directory(root: Path, path: Path) -> None:
    st = _checked(root, path)
    if (st.st_mode & 0o170000) != 0o040000:
        raise ValueError("Not a directory: " + str(path))


def _root() -> Path:
    raw = os.environ.get("ALTIUM_WORKSPACE_ROOT", "").strip()
    if not raw:
        # Default to BuildAnything projects directory if env var not explicitly set
        default_root = BRIDGE_DIR.parent.parent
        return default_root
    root = _parse_path(raw)
    if not root.is_absolute():
        raise ValueError("ALTIUM_WORKSPACE_ROOT must be an absolute path")
    _directory(root, root)
    return root


def _relative(root: Path, value: str) -> Path:
    path = _parse_path(value)
    if path.is_absolute() or path.drive or path.root:
        raise ValueError("Expected a path relative to the authorized root")
    result = root / path
    result.relative_to(root)
    return result


# ---------------------------------------------------------------------------
# MCP Tools
# ---------------------------------------------------------------------------

@mcp.tool
def check_altium_environment() -> dict[str, Any]:
    """Check installed and live running Altium Designer X2.EXE plus bridge readiness."""
    x2, pid = _find_x2_exe()
    return {
        "ok": x2 is not None,
        "x2_path": str(x2) if x2 else None,
        "running": pid is not None,
        "pid": pid,
        "version": x2.parent.name if x2 else None,
        "rpc_dir": str(RPC_DIR),
        "workspace_root": str(_root()),
        "trust_policy": TRUST_POLICY,
    }


@mcp.tool
def ping_altium(timeout_s: float = 25.0) -> dict[str, Any]:
    """Run a live DelphiScript ping inside the open Altium Designer window."""
    RPC_DIR.mkdir(parents=True, exist_ok=True)
    resp = RPC_DIR / f"ping_{uuid.uuid4().hex[:8]}.json"
    pas = RPC_DIR / "PingAltium.pas"
    prj = RPC_DIR / "PingAltium.PrjScr"
    pas.write_text(
        "Procedure PingAltium;\n"
        "Var\n"
        "    SL : TStringList;\n"
        "    DocName, DocKind : String;\n"
        "    WS : IWorkspace;\n"
        "    Doc : IDocument;\n"
        "    PCount : Integer;\n"
        "Begin\n"
        "    DocName := ''; DocKind := ''; PCount := 0;\n"
        "    WS := GetWorkspace;\n"
        "    If WS <> Nil Then\n"
        "    Begin\n"
        "        PCount := WS.DM_ProjectCount;\n"
        "        Doc := WS.DM_FocusedDocument;\n"
        "        If Doc <> Nil Then\n"
        "        Begin\n"
        "            DocName := Doc.DM_FullPath;\n"
        "            DocKind := Doc.DM_DocumentKind;\n"
        "        End;\n"
        "    End;\n"
        "    SL := TStringList.Create;\n"
        "    Try\n"
        "        SL.Add('OK|' + DocKind + '|' + IntToStr(PCount) + '|' + DocName);\n"
        f"        SL.SaveToFile('{_ps_str(str(resp.resolve()))}');\n"
        "    Finally\n"
        "        SL.Free;\n"
        "    End;\n"
        "End;\n",
        encoding="utf-8",
    )
    _write_prjscr(pas, prj)
    res = _dispatch_prjscr(prj, "PingAltium.pas>PingAltium", resp, timeout_s=timeout_s)
    if res.get("raw", "").startswith("OK|"):
        parts = res["raw"].split("|", 3)
        res.update({
            "ok": True,
            "doc_kind": parts[1] if len(parts) > 1 else "",
            "project_count": int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 0,
            "doc_path": parts[3] if len(parts) > 3 else "",
        })
    return res


@mcp.tool
def run_altium_script(
    delphi_code: str = "",
    procedure_name: str = "RunCustomScript",
    project_path: str = "",
    unit_and_proc: str = "",
    timeout_s: float = 35.0,
) -> dict[str, Any]:
    """Execute DelphiScript code or an existing .PrjScr/.PrjPcb procedure live in Altium Designer."""
    RPC_DIR.mkdir(parents=True, exist_ok=True)
    tag = uuid.uuid4().hex[:8]
    resp = RPC_DIR / f"script_{tag}.json"

    if project_path and unit_and_proc:
        return _dispatch_prjscr(Path(project_path), unit_and_proc, resp, timeout_s=timeout_s)

    if not delphi_code.strip():
        return {"ok": False, "error": "Provide either delphi_code or (project_path + unit_and_proc)."}

    pas = RPC_DIR / f"Custom_{tag}.pas"
    prj = RPC_DIR / f"Custom_{tag}.PrjScr"
    # Replace optional placeholder __RESPONSE_PATH__ with actual JSON response path
    code = delphi_code.replace("__RESPONSE_PATH__", _ps_str(str(resp.resolve())))
    pas.write_text(code, encoding="utf-8")
    _write_prjscr(pas, prj)
    return _dispatch_prjscr(prj, f"{pas.name}>{procedure_name}", resp, timeout_s=timeout_s)


@mcp.tool
def create_schematic_from_spec(
    output_sch_path: str,
    spec: dict[str, Any] | str,
    save_script_copy: str = "",
    timeout_s: float = 45.0,
) -> dict[str, Any]:
    """Generate and execute a live SchServer DelphiScript in Altium Designer that creates
    a complete wired schematic (.SchDoc) with components, pins, wires, net labels, and power ports.
    """
    if isinstance(spec, str):
        spec = json.loads(spec)
    RPC_DIR.mkdir(parents=True, exist_ok=True)
    out_path = Path(output_sch_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    tag = uuid.uuid4().hex[:8]
    resp = RPC_DIR / f"sch_{tag}.json"
    pas = RPC_DIR / f"BuildSch_{tag}.pas"
    prj = RPC_DIR / f"BuildSch_{tag}.PrjScr"
    proc = "BuildSchematicFromSpec"

    delphi = _generate_schematic_delphi(spec, str(out_path), resp, proc_name=proc)
    pas.write_text(delphi, encoding="utf-8")
    _write_prjscr(pas, prj)
    if save_script_copy:
        copy_p = Path(save_script_copy)
        copy_p.parent.mkdir(parents=True, exist_ok=True)
        copy_p.write_text(delphi, encoding="utf-8")

    result = _dispatch_prjscr(prj, f"{pas.name}>{proc}", resp, timeout_s=timeout_s)
    result["script_path"] = save_script_copy or str(pas)
    result["exists_on_disk"] = out_path.exists()
    return result


@mcp.tool
def build_pcb_from_spec(
    output_pcb_path: str,
    spec: dict[str, Any] | str,
    save_script_copy: str = "",
    timeout_s: float = 45.0,
) -> dict[str, Any]:
    """Generate and execute a live PCBServer DelphiScript in Altium Designer that creates
    a .PcbDoc with board outline, keepout, mounting holes, and Fusion-aligned component zones.
    """
    if isinstance(spec, str):
        spec = json.loads(spec)
    RPC_DIR.mkdir(parents=True, exist_ok=True)
    out_path = Path(output_pcb_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    tag = uuid.uuid4().hex[:8]
    resp = RPC_DIR / f"pcb_{tag}.json"
    pas = RPC_DIR / f"BuildPcb_{tag}.pas"
    prj = RPC_DIR / f"BuildPcb_{tag}.PrjScr"
    proc = "BuildPCBFromSpec"

    delphi = _generate_pcb_delphi(spec, str(out_path), resp, proc_name=proc)
    pas.write_text(delphi, encoding="utf-8")
    _write_prjscr(pas, prj)
    if save_script_copy:
        copy_p = Path(save_script_copy)
        copy_p.parent.mkdir(parents=True, exist_ok=True)
        copy_p.write_text(delphi, encoding="utf-8")

    result = _dispatch_prjscr(prj, f"{pas.name}>{proc}", resp, timeout_s=timeout_s)
    result["script_path"] = save_script_copy or str(pas)
    result["exists_on_disk"] = out_path.exists()
    return result


@mcp.tool
def inspect_altium_files(relative_path: str = ".") -> dict[str, Any]:
    """Inspect workspace entries without modifying files."""
    try:
        root = _root()
        target = _relative(root, relative_path)
        _directory(root, target)
        entries = []
        for entry in os.scandir(target):
            p = target / entry.name
            entries.append({
                "path": str(p.relative_to(root)),
                "type": "directory" if entry.is_dir() else "file",
                "size": None if entry.is_dir() else entry.stat().st_size,
            })
            if len(entries) >= MAX_SCAN_ENTRIES:
                break
        return {"ok": True, "entries": entries}
    except (OSError, ValueError) as exc:
        return {"ok": False, "error": str(exc)}


@mcp.tool
def export_altium_package(relative_output: str, content: str) -> dict[str, Any]:
    """Write explicit UTF-8 text package into the authorized workspace."""
    try:
        root = _root()
        dest = _relative(root, relative_output)
        dest.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix=".altium-", suffix=".tmp", dir=str(dest.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as stream:
                stream.write(content)
            os.replace(name, str(dest))
        except Exception:
            if os.path.exists(name):
                os.unlink(name)
            raise
        return {"ok": True, "path": str(dest.relative_to(root))}
    except (OSError, ValueError) as exc:
        return {"ok": False, "error": str(exc)}


def run_regression_tests() -> dict[str, Any]:
    """Verify DelphiScript codegen and X2 discovery without mutating user projects."""
    sample_sch = {
        "title": "SelfTest",
        "components": [
            {
                "designator": "U1",
                "comment": "MCU",
                "mpn": "ESP32-S3",
                "x_mil": 1000,
                "y_mil": 2000,
                "left_pins": [{"num": "1", "name": "3V3", "net": "3V3"}, {"num": "2", "name": "GND", "net": "GND"}],
                "right_pins": [{"num": "3", "name": "SDA", "net": "I2C_SDA"}],
            }
        ],
    }
    code = _generate_schematic_delphi(sample_sch, "C:/tmp/test.SchDoc", Path("C:/tmp/resp.json"))
    assert "SchServer.SchObjectFactory(eSchComponent" in code
    assert "_SchAddWire(" in code
    assert "_SchAddNet(SchDoc, 'I2C_SDA'" in code
    assert "_SchAddPower(SchDoc, 'GND'" in code
    x2, pid = _find_x2_exe()
    return {"ok": True, "x2_detected": str(x2) if x2 else None, "running_pid": pid}


if __name__ == "__main__":
    mcp.run(transport="stdio", show_banner=False)
