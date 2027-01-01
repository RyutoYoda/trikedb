"""Interactive HTML export: vis-network graph + in-browser SPARQL console.

The exported page is a small single-file "workbench" over the graph:
a searchable network view, a right-hand detail panel showing every
property of the clicked node (URLs become links — this is the RDF
promise: keep attaching facts as properties), change events drawn on
the line between the two objects they happened between, and a SPARQL
console powered by Oxigraph compiled to WASM (loaded from CDN on first
use, never hand-rolled).
"""

from __future__ import annotations

import base64
import json
import re
from html import escape
from importlib.resources import files
from pathlib import Path
from typing import Union

from . import __version__
from .model import TIME_ATTRS
from .workflows import _validate_workflows

PALETTE = [
    "#4f8ef7", "#f7784f", "#2fbf71", "#b04ff7", "#f7c34f",
    "#4ff7e3", "#f74f9e", "#8ef74f", "#f74f4f", "#4f6af7",
]


# An event is a fact that happened *at a time*. Anything without one is a
# plain relation, however wordy its object. The rule this replaces — "the
# object contains whitespace" — called 69 of the 127 predicates in the
# shipped Freebase demo change events, among them people.person.parents
# and book.author.works_written, and redrew 62% of the nodes as red
# diamonds. A relation is not an event just because it is spelled out.
_LEADING_DATE = re.compile(r"^\d{4}[-/]\d{1,2}")


def _is_event(triple) -> bool:
    """Does this triple record something that happened, and say when?

    Either a time attribute (``at:``/``when:``/... — the action-log form,
    which can also carry ``by:``, ``state:`` and the rest), or an object
    that opens with a date (the free-text form the examples have always
    used: ``o: "2025-04-01 adastra API v3: ..."``).
    """
    attrs = getattr(triple, "attrs", None) or {}
    if any(k in attrs for k in TIME_ATTRS):
        return True
    return bool(_LEADING_DATE.match(str(triple.o)))


def _levels(triples: list, nodes_meta: dict) -> dict:
    """A column number per node for the hierarchical ("flow") layout.

    vis-network works these out itself from edge direction, and gets them
    catastrophically wrong as soon as the graph has a cycle. A six-step
    process with one rework edge (review sends work back to build) and one
    shortcut into the same step came out 13,920px wide — 53 columns for 6
    steps, with the first step stranded 12,720px from everything else.
    Loops are not an edge case in a process graph; they are what a process
    graph is for.

    So the columns are computed here, over the DAG left after dropping the
    edges that close a loop: every node keeps a column, the back edge draws
    as an arrow pointing left, and the layout stays as wide as the process
    is long. Explicit `level` node properties still win — that is the
    documented way to pin a column by hand.
    """
    succ: dict = {}
    nodes: list = []
    for t in triples:
        for name in (t["s"], t["o"]):
            if name not in succ:
                succ[name] = []
                nodes.append(name)
        if t["s"] != t["o"]:            # a self-loop is its own back edge
            succ[t["s"]].append(t["o"])
    for name in nodes_meta:
        if name not in succ:
            succ[name] = []
            nodes.append(name)

    # Iterative DFS colouring: grey means "on the current path", so an edge
    # into a grey node is the one closing the loop. Recursion would blow the
    # stack on a long chain, and a graph this file can hold gets long.
    WHITE, GREY, BLACK = 0, 1, 2
    colour = dict.fromkeys(nodes, WHITE)
    back: set = set()
    for root in nodes:
        if colour[root] != WHITE:
            continue
        stack = [(root, iter(succ[root]))]
        colour[root] = GREY
        while stack:
            node, children = stack[-1]
            for child in children:
                if colour[child] == GREY:
                    back.add((node, child))
                elif colour[child] == WHITE:
                    colour[child] = GREY
                    stack.append((child, iter(succ[child])))
                    break
            else:
                colour[node] = BLACK
                stack.pop()

    indegree = dict.fromkeys(nodes, 0)
    for src, dests in succ.items():
        for dest in dests:
            if (src, dest) not in back:
                indegree[dest] += 1
    level = dict.fromkeys(nodes, 1)
    queue = [n for n in nodes if not indegree[n]]
    while queue:
        node = queue.pop(0)
        for dest in succ[node]:
            if (node, dest) in back:
                continue
            level[dest] = max(level[dest], level[node] + 1)
            indegree[dest] -= 1
            if not indegree[dest]:
                queue.append(dest)
    return level

_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>__TITLE__ · TrikeDB</title>
<script src="https://unpkg.com/vis-network@9.1.9/standalone/umd/vis-network.min.js"></script>
<style>
  :root { --bg: #14161b; --panel: #1e2129; --border: #32363f; --text: #e8e8ea; --dim: #9a9daa;
          --hdr: 52px; }
  body.light { --bg: #edf1f6; --panel: #ffffff; --border: #d7dae2; --text: #1b1e26; --dim: #646a78; }
  body { margin: 0; font-family: -apple-system, "Segoe UI", sans-serif; background: var(--bg); color: var(--text); overflow: hidden; }
  #graph { position: fixed; inset: var(--hdr) 0 0 0; }

  /* The action log, as a strip along the bottom. The graph draws an event
     where it happened — on the line between the two objects — which is the
     one thing a list cannot show; the strip puts the same events in time
     order, which is the one thing the graph cannot show. Both readings of
     the same triples, neither a replacement for the other. */
  #strip { position: fixed; left: 0; right: 0; bottom: 0; height: 58px; z-index: 19;
           display: none; align-items: stretch; background: var(--panel);
           border-top: 1px solid var(--border); }
  body.strip-on #strip { display: flex; }
  body.strip-on #graph { inset: var(--hdr) 0 58px 0; }
  body.strip-on #detail { bottom: 58px; }
  #strip .striphead { display: flex; flex-direction: column; justify-content: center;
            padding: 0 11px; border-right: 1px solid var(--border); cursor: pointer; min-width: 78px; }
  #strip .striphead:hover .striptitle { color: var(--text); }
  .striptitle { font-size: 10px; color: var(--dim); text-transform: uppercase; letter-spacing: .06em; }
  .stripcount { font-size: 11px; color: var(--text); font-family: ui-monospace, Menlo, monospace; }
  #striprail { display: flex; gap: 6px; align-items: center; overflow-x: auto; overflow-y: hidden;
               padding: 0 10px; flex: 1; scrollbar-width: thin; }
  #striprail::-webkit-scrollbar { height: 6px; }
  #striprail::-webkit-scrollbar-thumb { background: var(--border); border-radius: 3px; }
  .tick { flex: 0 0 auto; max-width: 250px; padding: 5px 8px; cursor: pointer;
          border: 1px solid var(--border); border-left: 2px solid #7a4444; border-radius: 7px; }
  .tick:hover { border-color: #f7784f; }
  .tick.on { border-color: #f7784f; background: #2c1d1a; }
  body.light .tick.on { background: #fbe6df; }
  .tick .tickhead { display: flex; gap: 6px; align-items: center; }
  .tick .ticknode { display: flex; gap: 6px; align-items: center; min-width: 0; margin-top: 3px; }
  .tick .ticknode .pred { flex: 0 0 auto; }
  .tick .tickname { font-size: 11px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
                    font-family: ui-monospace, Menlo, monospace; }
  body.light #strip .tick { border-left-color: #d89b9b; }

  /* One row while it fits, two when it does not. A fixed-height bar with
     no overflow puts the last buttons past the right edge of a narrow
     window, and since the body does not scroll, nothing can reach them:
     they are not hard to press, they are gone. Wrapping keeps every
     control on screen at any width, and --hdr carries the height the bar
     actually took to everything positioned below it. */
  #header { position: fixed; top: 0; left: 0; right: 0; min-height: 52px; z-index: 20;
            display: flex; flex-wrap: wrap; align-items: center; align-content: center;
            gap: 8px 10px; padding: 6px 14px; box-sizing: border-box;
            background: var(--panel); border-bottom: 1px solid var(--border); }
  #brand { display: flex; align-items: center; flex: 0 0 auto; }
  #brand img { display: block; width: 124px; height: auto; }
  /* The embedded logo is already transparent; do not add a light tile in
     dark mode, otherwise the brand is left behind on a white rectangle. */
  body:not(.light) #brand { background: transparent; border-radius: 0; padding: 0; }
  #header h1 { font-size: 15px; margin: 0; white-space: nowrap;
               max-width: min(44vw, 560px); overflow: hidden; text-overflow: ellipsis;
               border-left: 1px solid var(--border); padding-left: 12px; }
  /* Basis 0, not content width: a line breaks on base sizes before any
     item shrinks, so leaving these at their content width would wrap the
     bar at widths where it still fits. They grow back into the space the
     title and the tools leave, the legend three times faster because its
     chips are filters you click and this is a sentence you read once. */
  #subtitle { font-size: 11px; color: var(--dim); white-space: nowrap; overflow: hidden;
              text-overflow: ellipsis; flex: 1 1 0; min-width: 0; }
  /* labels slide horizontally when they outgrow the bar instead of vanishing */
  #legend { display: flex; gap: 8px; margin-left: 6px; overflow-x: auto; overflow-y: hidden;
            flex: 3 1 40px; min-width: 40px; max-width: 46vw; scrollbar-width: thin; }
  #legend::-webkit-scrollbar { height: 6px; }
  #legend::-webkit-scrollbar-thumb { background: var(--border); border-radius: 3px; }
  .lg { font-size: 10px; color: var(--dim); white-space: nowrap; }
  .lg.toggle { cursor: pointer; user-select: none; }
  .lg.off { opacity: .35; }
  .lg b { display: inline-block; width: 16px; height: 3px; border-radius: 2px; vertical-align: middle; margin-right: 4px; }
  .lg i { display: inline-block; width: 10px; height: 10px; border-radius: 3px; border: 2px solid;
          vertical-align: middle; margin-right: 4px; background: var(--bg); font-style: normal;
          font-size: 9px; line-height: 10px; text-align: center; font-weight: 700; }
  #tools { display: flex; flex-wrap: wrap; align-items: center; justify-content: flex-end;
           gap: 8px 10px; margin-left: auto; }
  #view-settings { position: relative; }
  #btn-view-settings, #btn-fit { width: 40px; height: 40px; padding: 0; display: grid;
    place-items: center; font-size: 21px; line-height: 1; }
  #btn-fit { font-size: 12px; }
  #view-settings-menu { position: absolute; top: calc(100% + 8px); right: 0; z-index: 30;
    width: 230px; padding: 12px; display: grid; gap: 8px; box-sizing: border-box;
    background: var(--panel); color: var(--text); border: 1px solid var(--border);
    border-radius: 10px; box-shadow: 0 12px 32px rgba(0,0,0,.3); }
  #view-settings-menu[hidden] { display: none; }
  .view-setting-row { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
  .view-setting-label { font-size: 12px; color: var(--dim); }
  .view-setting-row .btn { min-width: 76px; }
  #btn-guide { width: 100%; margin-top: 3px; text-align: left; }
  #graph-guide { width: min(560px, calc(100vw - 36px)); max-height: min(78vh, 680px);
    padding: 0; border: 1px solid var(--border); border-radius: 12px;
    background: var(--panel); color: var(--text); box-shadow: 0 18px 50px rgba(0,0,0,.4); }
  #graph-guide::backdrop { background: rgba(10,15,25,.55); }
  #graph-guide header { position: static; height: auto; padding: 16px 18px;
    border-bottom: 1px solid var(--border); background: var(--panel); }
  #graph-guide h2 { font-size: 17px; margin: 0; }
  #graph-guide-body { padding: 16px 20px; line-height: 1.55; font-size: 13px; }
  #graph-guide-body ul { padding-left: 20px; margin: 8px 0 14px; }
  #graph-guide-body li { margin: 7px 0; }
  #graph-guide-body a { color: #5a83b8; }
  #graph-guide-close { margin: 0 18px 16px auto; display: block; }
  #search { width: 210px; padding: 6px 9px; border-radius: 7px; border: 1px solid var(--border);
            background: var(--bg); color: var(--text); font-size: 12px; }
  .btn { padding: 6px 11px; border-radius: 7px; border: 1px solid var(--border); background: var(--bg);
         color: var(--text); font-size: 12px; cursor: pointer; white-space: nowrap; }
  .btn:hover { border-color: #5a83b8; }
  .btn.active { background: #2c4a6e; border-color: #5a83b8; }
  .btn.on { background: #2c4a6e; border-color: #5a83b8; }
  body.light .btn.active { background: #dbe6f7; }
  #workflow-picker { position: fixed; top: var(--hdr); right: 12px; z-index: 22;
                     width: min(360px, calc(100vw - 24px)); max-height: min(70vh, 520px);
                     overflow: auto; padding: 12px; box-sizing: border-box;
                     background: var(--panel); border: 1px solid var(--border);
                     border-radius: 10px; box-shadow: 0 12px 32px rgba(0,0,0,.35); }
  #workflow-picker[hidden] { display: none; }
  #workflow-picker-header { display: flex; align-items: center; justify-content: space-between;
    gap: 8px; margin-bottom: 8px; }
  #workflow-picker-title { font-size: 13px; font-weight: 700; }
  #workflow-picker-hint { color: var(--dim); font-size: 11px; line-height: 1.4; margin-bottom: 9px; }
  #workflow-picker .picker-row { display: flex; gap: 7px; margin-bottom: 9px; }
  #workflow-picker input, #workflow-picker select { min-width: 0; padding: 7px 8px;
    border: 1px solid var(--border); border-radius: 7px; background: var(--bg); color: var(--text); }
  #workflow-search { flex: 1; }
  #workflow-tag-filter { max-width: 52%; }
  #workflow-tag-label { align-self: center; color: var(--dim); font-size: 11px; white-space: nowrap; }
  #workflow-results-count { margin: 0 0 6px; }
  #workflow-list { display: grid; gap: 5px; }
  #workflow-more { width: 100%; margin-top: 6px; }
  .workflow-option { text-align: left; border: 1px solid var(--border); border-radius: 7px;
    background: transparent; color: var(--text); padding: 8px; cursor: pointer; }
  .workflow-option:hover, .workflow-option.selected { border-color: #5a83b8; background: rgba(79,142,247,.12); }
  .workflow-option .workflow-summary { display: block; color: var(--text); opacity: .84;
    margin-top: 4px; line-height: 1.4; font-size: 11px; font-weight: 400; }
  .workflow-option .workflow-facets { display: block; color: var(--text); opacity: .78;
    margin-top: 5px; line-height: 1.45; font-size: 11px; font-weight: 400; }
  .workflow-option small { display: block; color: var(--dim); margin-top: 4px; line-height: 1.45; }
  #workflow-context-row { display: flex; align-items: center; gap: 7px; margin-top: 10px;
    color: var(--dim); font-size: 11px; }
  #focus-depth { width: 54px; box-sizing: border-box; padding: 6px 5px; border-radius: 7px;
                 border: 1px solid var(--border); background: var(--bg); color: var(--text); font-size: 12px; }
  /* compact select-all / clear controls next to a group of toggles */
  .selbtn { font-size: 10px; padding: 3px 7px; border-radius: 6px; border: 1px solid var(--border);
            background: var(--bg); color: var(--dim); cursor: pointer; white-space: nowrap; }
  .selbtn:hover { border-color: #5a83b8; color: var(--text); }
  #legend-ctl { display: none; gap: 6px; flex-shrink: 0; align-items: center; }

  #sparql { position: fixed; top: var(--hdr); left: 0; right: 0; z-index: 19; display: none;
            background: var(--panel); border-bottom: 1px solid var(--border); padding: 10px 14px; }
  #sparql.open { display: block; }
  body.sparql-open #graph { top: calc(var(--hdr) + var(--sparql-height, 0px)); }
  /* never cover the detail panel (its close button stays visible and unambiguous) */
  body.detail-open #sparql { right: 330px; }
  /* The member-graph chips ran under the panel, which draws over them. */
  #graphbar { position: fixed; top: var(--hdr); left: 0; right: 0; z-index: 18; display: none;
              gap: 8px; align-items: center; padding: 7px 14px; background: var(--panel);
              border-bottom: 1px solid var(--border); overflow-x: auto; }
  body.detail-open #graphbar { right: 330px; }
  #sparql textarea { width: 100%; box-sizing: border-box; height: 74px; resize: vertical;
            background: var(--bg); color: var(--text); border: 1px solid var(--border); border-radius: 7px;
            font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px; padding: 8px; }
  #sparql .row { display: flex; gap: 10px; align-items: center; margin-top: 7px; }
  #sparql .hint { font-size: 11px; color: var(--dim); }
  #results { max-height: 200px; overflow: auto; margin-top: 8px; }
  #results table { border-collapse: collapse; font-size: 12px; font-family: ui-monospace, Menlo, monospace; }
  #results th, #results td { border: 1px solid var(--border); padding: 4px 10px; text-align: left; }
  #results th { color: #7aa3d8; }
  #results .err { color: #f7784f; font-size: 12px; white-space: pre-wrap; }

  #detail { position: fixed; top: var(--hdr); right: 0; bottom: 0; width: 330px; z-index: 18;
            background: var(--panel); border-left: 1px solid var(--border); padding: 14px 16px;
            box-sizing: border-box; overflow-y: auto; display: none; }
  #detail.open { display: block; }
  #detail h2 { font-size: 15px; margin: 0 40px 4px 0; word-break: break-all;
               font-family: ui-monospace, Menlo, monospace; }
  /* An id may be broken anywhere; a sentence may not. */
  #detail h2.human { word-break: normal; overflow-wrap: anywhere; font-family: inherit; }
  #detail .close { position: absolute; top: 10px; right: 12px; }
  /* Where this view was opened from. It names the destination rather
     than drawing a bare arrow, because one step back out of a
     declaration and one step back out of the log are different moves
     and the button is the only thing that can say which. */
  #detail .back { display: none; max-width: calc(100% - 46px); margin: 0 0 10px;
                  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
                  color: var(--dim); }
  #detail .back:hover { color: var(--text); }
  body.can-back #detail .back { display: block; }
  #detail h3 { font-size: 11px; color: var(--dim); text-transform: uppercase; letter-spacing: .06em;
               margin: 16px 0 6px; }
  .rel { padding: 7px 9px; border: 1px solid var(--border); border-radius: 8px; margin: 6px 0;
         font-size: 12px; overflow-wrap: anywhere; }
  .pred { display: inline-block; padding: 1px 7px; border-radius: 10px; font-size: 10px;
          font-family: ui-monospace, Menlo, monospace; color: #14161b; font-weight: 700; margin-right: 6px; }
  .rel .attr { color: var(--dim); font-size: 11px; margin-top: 4px;
               font-family: ui-monospace, Menlo, monospace; }
  .pred-meaning { display: inline; color: var(--dim); font-size: 11px; margin-right: 3px;
    line-height: 1.45; overflow-wrap: anywhere; }
  .event-note { margin-top: 8px; color: var(--dim); font-size: 11px; }
  .event-note summary { cursor: pointer; overflow-wrap: anywhere; }
  .event-note .full-note { margin-top: 7px; white-space: pre-wrap; overflow-wrap: anywhere; }
  .rel .attr a { color: #7aa3d8; }
  a.nodelink { color: var(--text); cursor: pointer; text-decoration: underline dotted; }
  #detail .nodeid { font-family: ui-monospace, Menlo, monospace; font-size: 11px;
                    color: var(--dim); margin: -4px 0 2px; }
  .deprecated { opacity: .55; }
  /* a predicate chip in the panel opens what that predicate declares */
  .pred[data-pred] { cursor: pointer; }
  .pred[data-pred]:hover { outline: 2px solid var(--text); outline-offset: 1px; }
  .rel .attr code { color: var(--text); word-break: normal; overflow-wrap: anywhere; }
  .rel .attr .rulekey { display: inline-block; min-width: 64px; color: var(--text); font-weight: 700; }
  .rel .attr.rulemore { margin-top: 2px; padding-left: 64px; }
  .rel.rule, .rel.rule .attr { word-break: normal; overflow-wrap: anywhere; }
  .rel .undeclared { color: var(--dim); font-size: 11px; margin-top: 4px; font-style: italic; }

  .state { display: inline-block; border: 1px solid #7a4444; border-radius: 7px; padding: 1px 7px;
           font-size: 10px; color: #f7784f; white-space: nowrap; letter-spacing: .02em;
           font-family: ui-monospace, Menlo, monospace; max-width: 100%; box-sizing: border-box;
           overflow: hidden; text-overflow: ellipsis; vertical-align: middle; }
  .when { font-size: 10px; color: var(--dim); white-space: nowrap;
          font-family: ui-monospace, Menlo, monospace; }
  .rel.event { border-left: 2px solid #7a4444; }
  .rel.event[data-node] { cursor: pointer; }
  .rel.event[data-node]:hover { border-color: #f7784f; }
  .rel.event .evhead .nodelink { font-family: ui-monospace, Menlo, monospace; font-size: 11px; }
  .rel.event .evhead { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; margin-bottom: 4px; }
  .rel.event .evwhat { font-size: 12px; }
  body.light .state { border-color: #d89b9b; color: #c73e1d; }
  body.light .rel.event { border-left-color: #d89b9b; }
  body.light .rel.event[data-node]:hover { border-color: #c73e1d; }
  /* Explorer layout. The complete graph remains on the canvas; navigation
     changes only which controls are visible and where they are placed. */
  :root { --sidew: 270px; }
  #sidebar { position: fixed; top: var(--hdr); left: 0; bottom: 0; width: var(--sidew);
    z-index: 19; box-sizing: border-box; overflow-y: auto; padding: 16px 14px 52px;
    background: var(--panel); border-right: 1px solid var(--border); scrollbar-width: thin; }
  #sidebar-footer { position: fixed; left: 0; bottom: 0; z-index: 20; width: var(--sidew);
    box-sizing: border-box; padding: 9px 14px 8px; border-top: 1px solid var(--border);
    background: var(--panel); color: var(--dim); font-size: 10px; }
  #sidebar h2 { margin: 18px 0 8px; color: var(--text); font-size: 14px;
    font-weight: 700; letter-spacing: 0; text-transform: none; }
  #sidebar h2:first-child { margin-top: 0; }
  #sidebar .nav-actions { display: grid; gap: 6px; }
  #sidebar .nav-actions .btn { width: 100%; text-align: left; min-height: 38px;
    white-space: normal; }
  #sidebar .nav-actions .btn:focus-visible, #sidebar summary:focus-visible,
  #sidebar #graphbar .btn:focus-visible { outline: 2px solid #8cb5f7; outline-offset: 2px; }
  #sidebar #nav-modes .btn.on {
    background: #2c4a6e; border-color: #5a83b8; font-weight: 700; }
  #sidebar #nav-modes .btn.on::before { content: "● "; color: #86c4ff; }
  #sidebar #focus-status { margin: 8px 0 12px; color: var(--dim); font-size: 11px;
    line-height: 1.45; overflow-wrap: anywhere; }
  #sidebar #nav-depth-group { margin: 12px 0 18px; }
  #sidebar #nav-depth-label { display: block; color: var(--text); font-size: 14px;
    font-weight: 700; }
  #sidebar .nav-help { margin: 4px 0 8px; color: var(--dim); font-size: 11px;
    line-height: 1.45; }
  #sidebar #nav-relation-guide { margin: 2px 0 10px; }
  #sidebar #nav-relation-guide .btn { width: 100%; text-align: left;
    white-space: normal; }
  #sidebar .nav-actions .btn:disabled { opacity: .5; cursor: not-allowed; }
  #sidebar .nav-group { margin-top: 15px; border-top: 1px solid var(--border);
    padding-top: 12px; }
  #sidebar .nav-group summary { cursor: pointer; color: var(--text); font-size: 12px;
    font-weight: 600; min-height: 30px; display: flex; align-items: center;
    list-style: none; }
  #sidebar .nav-group summary::-webkit-details-marker { display: none; }
  #sidebar .nav-group summary::after { content: "+"; margin-left: auto; padding-left: 12px;
    color: #2c4a6e; font-size: 20px; line-height: 1; font-weight: 500; }
  #sidebar .nav-group[open] summary::after { content: "−"; }
  #sidebar .nav-group[open] summary { margin-bottom: 8px; }
  #sidebar #graph-filter-count { color: var(--dim); font-weight: 400; }
  #sidebar #nav-layers .btn.active { background: var(--bg); border-color: var(--border); }
  #sidebar #nav-layers .btn.active::before { content: "☑ "; color: #7fd59c; }
  #sidebar #nav-layers .btn:not(.active)::before { content: "□ "; color: var(--dim); }
  #sidebar #search { width: 100%; box-sizing: border-box; }
  #sidebar #query-search { width: 100%; box-sizing: border-box; padding: 8px;
    border: 1px solid var(--border); border-radius: 7px; background: var(--bg);
    color: var(--text); font-size: 12px; }
  #sidebar #query-search-label { display: block; margin: 8px 0 5px;
    font-size: 12px; font-weight: 600; }
  #sidebar #search-count { display: block; min-height: 16px; text-align: right; }
  #sidebar #graphbar { position: static; display: none; flex-direction: column;
    align-items: stretch; gap: 5px; overflow: visible; padding: 0; border: 0;
    background: none; }
  #sidebar #graphbar .btn { width: 100%; text-align: left; overflow: hidden;
    text-overflow: ellipsis; }
  #sidebar #graphbar .btn.active { background: var(--bg); border-color: var(--border); }
  #sidebar #graphbar .btn::before { content: "□ "; color: var(--dim); }
  #sidebar #graphbar .btn.active::before { content: "☑ "; color: #7fd59c; }
  #sidebar #graphbar .lg { display: none; }
  #sidebar #graphbar .selbtn { width: fit-content; }
  #sidebar #legend { display: flex; flex-direction: column; align-items: flex-start;
    gap: 8px; margin: 0; max-width: none; overflow: visible; }
  #sidebar #legend-ctl { margin: 8px 0; }
  #sidebar #nav-relations-list { display: grid; gap: 4px; }
  #sidebar #nav-relations-list .lg { display: flex; gap: 7px; align-items: flex-start;
    min-width: 0; padding: 5px 2px; white-space: normal; line-height: 1.4; }
  #sidebar #nav-relations-list .lg b { flex: 0 0 16px; margin-top: 7px; }
  #sidebar #nav-relations-list .relation-text { display: grid; min-width: 0;
    overflow-wrap: anywhere; }
  #sidebar #nav-relations-list .relation-name { color: var(--text); font-size: 12px;
    font-family: ui-monospace, Menlo, monospace; }
  #sidebar #nav-relations-list .relation-description { color: var(--dim);
    font-size: 12px; }
  #sidebar #workflow-picker { position: static; width: 100%; max-height: none;
    overflow: visible; padding: 9px; margin-top: 8px; box-shadow: none; }
  #sidebar #workflow-picker .picker-row { flex-wrap: wrap; }
  #sidebar #workflow-search { flex: 0 0 100%; box-sizing: border-box; width: 100%; }
  #sidebar #workflow-tag-label { flex: 0 0 100%; }
  #sidebar #workflow-tag-filter { flex: 0 0 100%; box-sizing: border-box;
    width: 100%; max-width: 100%; }
  #sidebar #nav-workflow-context { margin: 8px 0 2px; color: var(--dim); font-size: 11px; }
  #sidebar #nav-workflow-context label { display: flex; gap: 6px; align-items: center; }
  #sidebar .lg.toggle:focus-visible { outline: 2px solid #8cb5f7;
    outline-offset: 3px; border-radius: 3px; }
  #sidebar #focus-depth { width: 100%; margin-top: 6px; }
  #graph { left: var(--sidew); }
  body.strip-on #graph { left: var(--sidew); }
  #strip, #sparql { left: var(--sidew); }
  #sparql { top: var(--hdr) !important; }
  #btn-sidebar { flex: 0 0 auto; }
  body.sidebar-closed #sidebar { transform: translateX(-100%); }
  body.sidebar-closed #graph, body.sidebar-closed #strip,
  body.sidebar-closed #sparql { left: 0; }
  body.sidebar-closed.strip-on #graph { left: 0; }
  @media (max-width: 760px) {
    #sidebar { box-shadow: 12px 0 30px rgba(0,0,0,.3); }
    #graph, body.strip-on #graph, #strip, #sparql { left: 0; }
    #subtitle { display: none; }
  }
</style>
</head>
<body class="light">
<div id="header">
  <button class="btn" id="btn-sidebar" type="button" aria-controls="sidebar" aria-expanded="true" title="toggle explorer">☰</button>
  <div id="brand"><img src="data:image/png;base64,__BRAND_LOGO__" alt="TrikeDB"></div>
  <h1 title="__TITLE__">__TITLE__</h1>
  <div id="subtitle">__SUBTITLE__</div>
  <div id="legend"></div>
  <span id="legend-ctl"></span>
  <div id="tools">
    <input id="search" placeholder="search nodes...">
    <span id="search-count" style="font-size: 11px; color: var(--dim); min-width: 34px;"></span>
    <button class="btn" id="btn-tosparql" title="turn this search into an editable SPARQL query">text2sparql</button>
    <button class="btn" id="btn-sparql">SPARQL</button>
    <button class="btn" id="btn-events" title="every event in time order, newest first">events</button>
    <button class="btn" id="btn-onto" title="all predicate types and their declarations: domain, range, requires, by">predicates</button>
    <button class="btn" id="btn-workflow" title="open the workflow picker" aria-expanded="false" aria-pressed="false" hidden>workflow</button>
    <span id="focus-label" title="maximum number of relations to follow">hop</span>
    <input id="focus-depth" type="number" min="0" step="1" inputmode="numeric" placeholder="空欄＝制限なし" aria-label="number of relation hops when focusing a node; blank means unlimited" title="node focus depth; blank means unlimited">
    <button class="btn" id="btn-unfocus" title="clear the selection and return to the whole graph" hidden>← 全体に戻る</button>
    <button class="btn" id="btn-fit">Fit</button>
    <div id="view-settings">
      <button class="btn" id="btn-view-settings" type="button" aria-label="Display settings" title="Display settings" aria-controls="view-settings-menu" aria-expanded="false">⚙</button>
      <div id="view-settings-menu" role="group" aria-label="Display settings" hidden>
        <div class="view-setting-row"><span class="view-setting-label" id="setting-language-label">Language</span><button class="btn" id="btn-language" type="button" title="Switch to Japanese">日本語</button></div>
        <div class="view-setting-row"><span class="view-setting-label" id="setting-theme-label">Theme</span><button class="btn" id="btn-theme" title="switch to dark mode">dark</button></div>
        <div class="view-setting-row"><span class="view-setting-label" id="setting-shape-label">Node shape</span><button class="btn" id="btn-shape" type="button" aria-label="switch node shape to circle" title="switch node shape to circle" aria-pressed="false">□</button></div>
        <div class="view-setting-row"><span class="view-setting-label" id="setting-edge-label">Edge lines</span><button class="btn" id="btn-edge-style" type="button" aria-label="switch edges to straight lines" title="switch edges to straight lines" aria-pressed="false">curve</button></div>
        <button class="btn" id="btn-guide" type="button">Graph guide</button>
      </div>
    </div>
  </div>
</div>

<dialog id="graph-guide" aria-labelledby="graph-guide-title">
  <header><h2 id="graph-guide-title">Graph guide</h2></header>
  <div id="graph-guide-body">
    <div id="graph-guide-en">
      <ul>
        <li>Nodes are things in the graph. Their outline color marks the node type.</li>
        <li>An arrow points from the subject to the object. Its label is the predicate.</li>
        <li>Dashed lines mark a deprecated relationship or a dated event. A red diamond is event text, not a regular entity.</li>
        <li>Circle size reflects how many relationships touch a node. The default is circles with straight lines; use the gear menu to switch to boxes or curved lines.</li>
      </ul>
      <a href="https://github.com/RyutoYoda/trikedb/blob/main/docs/GRAPH_UI_GUIDE.md" target="_blank" rel="noopener noreferrer">Read the full graph guide on GitHub</a>
    </div>
    <div id="graph-guide-ja" hidden>
      <ul>
        <li>ノードはグラフ内のものごとです。枠線の色はノード種別を表します。</li>
        <li>矢印は主語から目的語へ向き、線のラベルは関係の名前です。</li>
        <li>点線は廃止済みの関係か、時刻付きイベントを示します。赤いダイヤは通常のものごとではなく、イベント本文です。</li>
        <li>丸の大きさは、そのノードにつながる関係の数を表します。初期表示は丸と直線です。歯車メニューから四角や曲線に切り替えられます。</li>
      </ul>
      <a href="https://github.com/RyutoYoda/trikedb/blob/main/docs/GRAPH_UI_GUIDE_jp.md" target="_blank" rel="noopener noreferrer">GitHubで詳しい説明を読む</a>
    </div>
  </div>
  <button class="btn" id="graph-guide-close" type="button">Close</button>
</dialog>

<aside id="sidebar" aria-label="Graph explorer">
  <h2 id="nav-title-view">View</h2>
  <div id="nav-modes" class="nav-actions"></div>
  <div id="focus-status" aria-live="polite">Showing the whole graph</div>
  <h2 id="nav-title-search">Search</h2>
  <div id="nav-search"></div>
  <div id="nav-depth-group">
    <label id="nav-depth-label" for="focus-depth">Node and SPARQL result range</label>
    <p id="nav-depth-help" class="nav-help">How many links from a selected node or SPARQL match to show? Large graphs start at 2; 0 shows matches only, blank means unlimited.</p>
    <div id="nav-depth"></div>
  </div>
  <div id="nav-workflows"></div>
  <div id="nav-workflow-context">
    <label id="workflow-context-row" title="Expand tools, data objects, and other assets linked to workflow steps"><input id="workflow-context" type="checkbox"><span id="workflow-context-label">関連部品をグラフに展開</span></label>
  </div>
  <details id="nav-advanced" class="nav-group">
    <summary id="nav-title-advanced">Advanced queries</summary>
    <p id="nav-query-help" class="nav-help">Search subjects, relations and objects, or write a SPARQL query.</p>
    <label id="query-search-label" for="query-search">Search graph facts</label>
    <input id="query-search" type="search" placeholder="Search subjects, relations, objects...">
    <div id="nav-advanced-actions" class="nav-actions"></div>
  </details>
  <details id="nav-workspaces" class="nav-group">
    <summary><span id="nav-title-workspaces">Workspaces</span> <span id="graph-filter-count"></span></summary>
    <div id="nav-graphs"></div>
  </details>
  <details id="nav-node-types" class="nav-group">
    <summary id="nav-title-types">Node types</summary>
    <div id="nav-types"></div>
  </details>
  <details id="nav-relations" class="nav-group">
    <summary id="nav-title-relations">Relations</summary>
    <div id="nav-relation-guide"></div>
    <div id="nav-relations-list"></div>
  </details>
  <h2 id="nav-title-layers">Layers</h2>
  <div id="nav-layers" class="nav-actions"></div>
  <div id="sidebar-footer">TrikeDB v__VERSION__</div>
</aside>
<div id="graphbar"></div>
<section id="workflow-picker" hidden aria-label="workflow selector">
  <div id="workflow-picker-header">
    <span id="workflow-picker-title">ワークフローを選択</span>
    <button class="btn" id="workflow-picker-close" type="button" aria-label="close workflow picker">閉じる</button>
  </div>
  <div id="workflow-picker-hint"></div>
  <div class="picker-row">
    <input id="workflow-search" type="search" placeholder="search workflows...">
    <label id="workflow-tag-label" for="workflow-tag-filter">分類タグ</label>
    <select id="workflow-tag-filter" aria-label="filter workflows by classification"><option value="">すべて</option></select>
  </div>
  <div id="workflow-results-count" class="hint" aria-live="polite"></div>
  <div id="workflow-list"></div>
  <button id="workflow-more" class="btn" type="button" hidden>さらに表示</button>
</section>

<div id="sparql">
  <textarea id="sparql-input" spellcheck="false">SELECT ?s ?p ?o WHERE { ?s ?p ?o } LIMIT 20</textarea>
  <div class="row">
    <button class="btn" id="btn-run">Run</button>
    <span class="hint">SPARQL 1.1 via Oxigraph (WASM) &middot; prefixes <code>t:</code> and <code>rdf:</code> are pre-bound &middot; edge attrs are reified (<code>?st rdf:subject ?s ; t:note ?n</code>) &middot; result nodes and their connections are shown in the graph</span>
  </div>
  <div id="results"></div>
</div>

<div id="detail">
  <button class="btn close" id="btn-close" title="close (Esc)">&times;</button>
  <button class="btn back" id="btn-back"></button>
  <div id="detail-body"></div>
</div>

<div id="graph"></div>

<div id="strip">
  <div class="striphead" id="btn-fulllog" title="open the whole log in the panel">
    <span class="striptitle" id="strip-title">action log</span>
    <span class="stripcount" id="stripcount"></span>
  </div>
  <div id="striprail"></div>
</div>

<script>
const show = (v) => (v !== null && typeof v === "object") ? JSON.stringify(v) : String(v);
const esc = (s) => show(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
  .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
const linkify = (s) => {
  const text = show(s);
  const rx = /https?:\\/\\/[^\\s<>"']+/g;
  let result = "", start = 0;
  for (const match of text.matchAll(rx)) {
    result += esc(text.slice(start, match.index));
    const url = match[0];
    result += '<a href="' + esc(url) + '" target="_blank" rel="noopener">' + esc(url) + '</a>';
    start = match.index + url.length;
  }
  return result + esc(text.slice(start));
};

// Move the existing controls into the HTML workbench's own explorer. Keeping
// their IDs and listeners intact preserves filters, focus, and workflow mode.
const place = (id, target) => document.getElementById(target).appendChild(document.getElementById(id));
for (const id of ["search", "search-count"]) place(id, "nav-search");
for (const id of ["btn-unfocus", "btn-workflow"]) place(id, "nav-modes");
place("btn-events", "nav-layers");
place("btn-onto", "nav-relation-guide");
for (const id of ["btn-sparql", "btn-tosparql"]) place(id, "nav-advanced-actions");
place("workflow-picker", "nav-workflows");
place("graphbar", "nav-graphs");
for (const id of ["legend-ctl", "legend"]) place(id, "nav-types");
document.getElementById("focus-label").remove();
place("focus-depth", "nav-depth");
let uiJa = (new URLSearchParams(location.search).get("lang") || navigator.language)
  .toLowerCase().startsWith("ja");
const UI_TEXT = {
  "nav-title-view": ["表示", "View"], "nav-title-search": ["検索", "Search"],
  "nav-title-workspaces": ["ワークスペース", "Workspaces"],
  "nav-title-types": ["ノード種別", "Node types"],
  "nav-title-relations": ["関係の種類", "Relations"],
  "btn-guide": ["グラフの見方", "Graph guide"],
  "graph-guide-title": ["グラフの見方", "Graph guide"],
  "graph-guide-close": ["閉じる", "Close"],
  "nav-title-layers": ["表示レイヤー", "Layers"],
  "nav-title-advanced": ["高度な検索", "Advanced queries"],
  "nav-depth-label": ["選択・SPARQL結果の表示範囲", "Node and SPARQL result range"],
  "btn-workflow": ["ワークフローを選ぶ", "Choose workflow"],
  "workflow-context-label": ["関連部品をグラフに展開", "Expand related assets in graph"],
  "nav-depth-help": ["起点から何段先まで表示するか。大きいグラフは初期値2段。0は該当ノードだけ、1は直接つながる先まで、空欄は制限なし。",
    "How many links from a selected node or SPARQL match to show? Large graphs start at 2; 0 shows matches only, blank means unlimited."],
  "nav-query-help": ["主語・関係・目的語をまとめて検索できます。SPARQLを直接編集することもできます。",
    "Search subjects, relations and objects, or write a SPARQL query."],
  "query-search-label": ["グラフの事実を検索", "Search graph facts"],
  "btn-tosparql": ["検索語からSPARQLを作って実行", "Search with SPARQL"],
  "workflow-picker-title": ["ワークフローを選択", "Choose a workflow"],
  "workflow-picker-close": ["閉じる", "Close"],
  "workflow-tag-label": ["分類タグ", "Tag"],
  "workflow-more": ["さらに表示", "Show more"],
  "btn-run": ["実行", "Run"], "strip-title": ["変更履歴", "Action log"],
};
function applyStaticLanguage() {
  document.documentElement.lang = uiJa ? "ja" : "en";
  for (const [id, labels] of Object.entries(UI_TEXT))
    document.getElementById(id).textContent = labels[uiJa ? 0 : 1];
  for (const [id, labels] of Object.entries({
    "setting-language-label": ["言語", "Language"],
    "setting-theme-label": ["テーマ", "Theme"],
    "setting-shape-label": ["ノード形状", "Node shape"],
    "setting-edge-label": ["線", "Edge lines"],
  })) document.getElementById(id).textContent = labels[uiJa ? 0 : 1];
  const settingsButton = document.getElementById("btn-view-settings");
  settingsButton.title = uiJa ? "表示設定" : "Display settings";
  settingsButton.setAttribute("aria-label", settingsButton.title);
  document.getElementById("view-settings-menu").setAttribute("aria-label", settingsButton.title);
  document.getElementById("graph-guide-ja").hidden = !uiJa;
  document.getElementById("graph-guide-en").hidden = uiJa;
  for (const [id, labels] of Object.entries({
    search: ["ノードを検索…", "search nodes..."],
    "query-search": ["主語・関係・目的語を検索…", "Search subjects, relations, objects..."],
    "workflow-search": ["ワークフローを検索…", "search workflows..."],
    "focus-depth": ["空欄＝制限なし", "blank = unlimited"],
  })) document.getElementById(id).placeholder = labels[uiJa ? 0 : 1];
  const button = document.getElementById("btn-language");
  button.textContent = uiJa ? "English" : "日本語";
  button.title = uiJa ? "Switch to English" : "日本語に切り替える";
  button.setAttribute("aria-label", button.title);
}
applyStaticLanguage();
const settingsButton = document.getElementById("btn-view-settings");
const settingsMenu = document.getElementById("view-settings-menu");
settingsButton.onclick = () => {
  const open = settingsMenu.hidden;
  settingsMenu.hidden = !open;
  settingsButton.setAttribute("aria-expanded", String(open));
};
document.addEventListener("click", event => {
  if (!document.getElementById("view-settings").contains(event.target)) {
    settingsMenu.hidden = true;
    settingsButton.setAttribute("aria-expanded", "false");
  }
});
document.addEventListener("keydown", event => {
  if (event.key === "Escape" && !settingsMenu.hidden) {
    settingsMenu.hidden = true;
    settingsButton.setAttribute("aria-expanded", "false");
    settingsButton.focus();
  }
});
const graphGuide = document.getElementById("graph-guide");
document.getElementById("btn-guide").onclick = () => graphGuide.showModal();
document.getElementById("graph-guide-close").onclick = () => graphGuide.close();
graphGuide.addEventListener("click", event => {
  if (event.target === graphGuide) graphGuide.close();
});
if (matchMedia("(max-width: 760px)").matches) document.body.classList.add("sidebar-closed");
const sidebarToggle = document.getElementById("btn-sidebar");
sidebarToggle.setAttribute("aria-expanded", String(!document.body.classList.contains("sidebar-closed")));
sidebarToggle.onclick = () => {
  const closed = document.body.classList.toggle("sidebar-closed");
  sidebarToggle.setAttribute("aria-expanded", String(!closed));
  requestAnimationFrame(() => network.redraw());
};

const TRIPLES = __TRIPLES__;
const PREDICATES = Object.assign(Object.create(null), __PREDICATES__);
const NODES_META = Object.assign(Object.create(null), __NODES_META__);
const NODE_TYPES = Object.assign(Object.create(null), __NODE_TYPES__);
const NT = __NT__;
const EVENT_PREDICATES = __EVENT_PREDICATES__;
const EVENT_NODES = __EVENT_NODES__;      // event objects that are payloads, not nodes
const RULES = __RULES__;                  // what each predicate declares about itself
const RULE_ORDER = ["domain", "range", "requires", "by"];
const RULE_SAYS = {
  domain: "subject must be",
  range: "object must be",
  requires: "must have happened first",
  by: "may only be done by",
};
const GRAPHS = Object.assign(Object.create(null), __GRAPHS__);   // workspace: {graph name: color}; {} otherwise
const LEVELS = Object.assign(Object.create(null), __LEVELS__);   // computed column per node; a `level` prop overrides
const WORKFLOW_PREDICATES = __WORKFLOW_PREDICATES__;
const WORKFLOW_MEMBERSHIP_PREDICATE = __WORKFLOW_MEMBERSHIP_PREDICATE__;
const BASE = "urn:trikedb:";

// which member graph(s) each node belongs to (workspace unions only)
const nodeGraphs = Object.create(null);
TRIPLES.forEach(t => {
  if (t.graph) {
    (nodeGraphs[t.s] ??= new Set()).add(t.graph);
    (nodeGraphs[t.o] ??= new Set()).add(t.graph);
  }
});
// grid anchors: each member graph gets a cell so projects tile side by side
const gnames = Object.keys(GRAPHS);
const anchors = Object.create(null);
if (gnames.length > 1) {
  const cols = Math.ceil(Math.sqrt(gnames.length)), CELL = 1900;
  gnames.forEach((g, i) => { anchors[g] = { x: (i % cols) * CELL, y: Math.floor(i / cols) * CELL }; });
}
const jitter = (id, salt) => {
  let h = salt;
  for (const c of id) h = (h * 31 + c.charCodeAt(0)) % 997;
  return h - 498;
};

// ---------------------------------------------------------------- graph
const ids = [...new Set([...TRIPLES.flatMap(t => [t.s, t.o]), ...Object.keys(NODES_META)])];
// Edge labels and pointer interaction redraw the complete canvas. Treat a
// graph as large before it becomes visibly sluggish, rather than waiting for
// 500 nodes; the edge count matters too because labels are drawn per edge.
const largeGraph = ids.length > 150 || TRIPLES.length > 250;
// Never pass user names into the renderer's object-keyed internal indexes.
const nodeIds = new Map(ids.map((name, i) => [name, i]));
const visualIds = names => names.map(name => nodeIds.get(name));
const degree = Object.create(null);
TRIPLES.forEach(t => { degree[t.s] = (degree[t.s] || 0) + 1; degree[t.o] = (degree[t.o] || 0) + 1; });
const wrap = (id) => id.length > 14 ? id.replace(/([_\\-])/g, "$1\\n").replace(/\\n$/, "") : id;
// ------------------------------------------------------- action layer
// An event belongs to the node it happened to: its SUBJECT. That node
// carries the state, so the state is shown on it and its history hangs
// off it. The object is either a node in its own right (a named event,
// a proposal record) or a scrap of free text that exists nowhere else —
// and only the latter is drawn as a payload diamond. Redrawing every
// object of an event triple as a diamond, as this used to, stripped 32
// real entities in the shipped demo of their type, label and column and
// stranded them in a row of their own: an event tied to nothing.
const isEventTriple = (t) => EVENT_PREDICATES.includes(t.p);
const eventTriples = TRIPLES.filter(isEventTriple);
// What an action is written in, on both grounds. Set on the edge itself,
// so the theme's default edge colour does not swallow it.
const EVENT_EDGE_FONT = { dark: "#f7784f", light: "#b3261e" };
const eventNodes = new Set(EVENT_NODES);

const TIME_KEYS = ["at", "when", "date", "time", "timestamp", "occurred", "recorded"];
const STATE_KEYS = ["state", "status"];
const facet = (t, keys) => { for (const k of keys) if (t[k] !== undefined) return String(t[k]); return ""; };
const timeOf = (t) => facet(t, TIME_KEYS) ||
  (String(t.o).match(/^\\d{4}[-/]\\d{1,2}(?:[-/]\\d{1,2})?/) || [""])[0];
const stateOf = (t) => facet(t, STATE_KEYS);

// A sort key, not the string anyone sees: pad every number so 2025/4/1
// lands where 2025-04-01 does, then drop the separators so two spellings
// of the same day compare equal instead of comparing their punctuation.
const timeKey = (t) => timeOf(t).replace(/\\d+/g, (d) => d.padStart(4, "0"))
                                .replace(/\\D/g, "");
// Newest first. Two events can land on the same day, and a stable sort
// then leaves the FIRST one standing as the latest — the opposite of true
// for a log you append to. File order breaks the tie: written later,
// happened later.
const eventOrder = new Map(eventTriples.map((t, i) => [t, i]));
const byTime = (a, b) =>
  timeKey(b).localeCompare(timeKey(a)) || eventOrder.get(b) - eventOrder.get(a);
const eventsOf = Object.create(null);   // node -> its own events, newest first
eventTriples.forEach(t => (eventsOf[t.s] ??= []).push(t));
Object.values(eventsOf).forEach(l => l.sort(byTime));
// ...and the events written from the other node's side. Once an event grows
// its own properties it becomes an object — a price change with a before and
// an after — and then the product is the OBJECT of the event, not its
// subject. Without this fold, promoting an event to an object cuts every
// object it touches off from its own history. Same rule as history() in
// Python: history folds both ways, state does not, because the change is
// what is 'applied' — not the product, and certainly not the approver.
const incomingOf = Object.create(null);
eventTriples.forEach(t => { if (t.o !== t.s) (incomingOf[t.o] ??= []).push(t); });
Object.values(incomingOf).forEach(l => l.sort(byTime));
// The state act() wrote onto the node, if it wrote one; otherwise the state
// the node's last event left it in, which is how a graph hand-written in
// YAML says the same thing. Same rule as TrikeDB.state() in Python.
const currentState = (id) => {
  const stored = (NODES_META[id] || {}).state;
  if (stored !== undefined && stored !== null && stored !== "") return String(stored);
  for (const t of eventsOf[id] || []) { const s = stateOf(t); if (s) return s; }
  return "";
};
// vis-network requires levels on ALL nodes or NONE, and works them out
// itself — badly — when given none: one rework edge and a six-step process
// spread over 53 columns. LEVELS covers every node, and a `level` property
// still overrides it. Events go one past the max.
const levelOf = (id) => {
  const explicit = (NODES_META[id] || {}).level;
  return typeof explicit === "number" ? explicit : LEVELS[id];
};
const nodeLevels = ids.filter(id => !eventNodes.has(id)).map(levelOf);
const useLevels = nodeLevels.length > 0 && nodeLevels.every(l => typeof l === "number");
const maxLevel = useLevels ? Math.max(...nodeLevels) : 0;
const nodes = new vis.DataSet(ids.map(id => {
  if (eventNodes.has(id)) {
    const n = { id: nodeIds.get(id), label: id.length > 26 ? id.slice(0, 26) + "\\u2026" : id, shape: "diamond", size: 9,
                color: { border: "#f74f4f", background: "#3a1f1f" }, font: { color: "#f0a0a0", size: 10 } };
    if (useLevels) n.level = maxLevel + 1;
    return n;
  }
  const meta = NODES_META[id] || {};
  const nodeDegree = degree[id] || 1;
  // Keep circle labels inside their nodes and their size stable across theme
  // updates. `value` delegates sizing to vis-network and can shrink nodes
  // after a style update; explicit size retains a small degree signal without
  // reducing one-link nodes to tiny rings around their labels.
  const circleSize = 34 + Math.min(Math.max(0, nodeDegree - 1), 10) * 2.5;
  const n = { id: nodeIds.get(id), label: meta.label ? String(meta.label) : wrap(id), size: circleSize };
  const evs = eventsOf[id];
  if (evs) {   // this node has a history: read its state off the node itself
    const st = currentState(id);
    n.label += "\\n\\u25B8 " + (st || evs.length + (evs.length > 1 ? " events" : " event"));
    n.borderWidth = 3;
  }
  const tc = NODE_TYPES[meta.type];
  if (tc) n.color = { border: tc, background: "#1e2129",
                      highlight: { border: "#ffffff", background: "#2c4a6e" } };
  if (useLevels) n.level = levelOf(id);
  const g0 = nodeGraphs[id] ? [...nodeGraphs[id]][0] : null;
  if (g0 && anchors[g0]) {   // seed each project into its grid cell
    n.x = anchors[g0].x + jitter(id, 7) * 1.4;
    n.y = anchors[g0].y + jitter(id, 13) * 1.4;
  }
  return n;
}));
// A hub's edges all start at the same point, so their midpoints — where the
// label goes — land on top of each other and predicates pile into one smear.
// Large graphs need lanes everywhere; small graphs need them only when a
// node has a real fan-out. Triple count alone misses the tiny examples that
// teach the graph: ten facts can already put several labels through one hub.
const spreadLabels = TRIPLES.length > 150;
const spreadSmallHubLabels = !spreadLabels && Object.values(degree).some(n => n >= 3);
const LANES = [0, -11, 11, -22, 22, -33, 33];
const laneCount = Object.create(null);
const eventEdgeIds = [];
const edgeLabels = [];
const edges = new vis.DataSet(TRIPLES.map((t, i) => {
  const e = { id: i, from: nodeIds.get(t.s), to: nodeIds.get(t.o), label: t.p,
              color: { color: PREDICATES[t.p], highlight: "#ffffff" } };
  const font = {};
  if (spreadLabels || spreadSmallHubLabels) {
    const hub = (degree[t.s] || 0) >= (degree[t.o] || 0) ? t.s : t.o;
    const k = (laneCount[hub] = (laneCount[hub] || 0) + 1) - 1;
    font.vadjust = LANES[k % LANES.length];
  }
  // An action happens BETWEEN two objects, so that is where it is drawn:
  // on the line, in its own colour, reading when it happened and what
  // state it left behind. Filed away in a strip along the bottom instead,
  // an event stops being part of the graph and becomes a ticker that
  // looks like it belongs to nothing — which is exactly how it read.
  if (isEventTriple(t)) {
    const when = timeOf(t), st = stateOf(t);
    const said = [when, st ? "\\u25B8 " + st : ""].filter(Boolean).join("  ");
    if (said) e.label = said;
    e.width = 2;
    font.color = EVENT_EDGE_FONT.dark;
    eventEdgeIds.push(i);
  }
  if (Object.keys(font).length) e.font = font;
  // the predicate leads the tooltip too: on a busy canvas the label a line
  // belongs to is not always the one nearest the cursor
  const lines = [t.p];
  Object.entries(t).filter(([k]) => !["s", "p", "o"].includes(k))
        .forEach(([k, v]) => lines.push(k + ": " + v));
  e.title = document.createElement("div");
  e.title.textContent = lines.join("\\n");
  if (t.deprecated || EVENT_PREDICATES.includes(t.p)) e.dashes = true;
  edgeLabels[i] = e.label;
  if (largeGraph) {
    e.label = "";
    e.arrows = { to: { enabled: false } };
  }
  return e;
}));
const FLOW_OPTS = {
  layout: { hierarchical: { enabled: true, direction: "LR", sortMethod: "directed",
                            levelSeparation: 240, nodeSpacing: 95, treeSpacing: 130 } },
  physics: { enabled: false },
};
const FREE_OPTS = {
  layout: { hierarchical: { enabled: false } },
  // The solver's defaults let nodes settle on top of each other, which on a
  // graph of any size reads as one illegible clump. avoidOverlap keeps them
  // apart and the longer spring gives labels room; the extra stabilization
  // steps are what that arrangement needs to actually come to rest.
  physics: { enabled: true, solver: "forceAtlas2Based",
             forceAtlas2Based: { gravitationalConstant: -120, centralGravity: 0.008,
                                 springLength: 190, springConstant: 0.05, avoidOverlap: 1 },
             stabilization: { iterations: largeGraph ? 100 : Math.min(1200, Math.max(200, ids.length * 12)) } },
};
let flow = __FLOW_DEFAULT__;
let nodeShape = "circle";
let edgeStyle = "straight";
try { if (localStorage.getItem("trikedb-node-shape") === "circle") nodeShape = "circle"; } catch (e) {}
try {
  const savedEdgeStyle = localStorage.getItem("trikedb-edge-style");
  if (savedEdgeStyle === "curve" || savedEdgeStyle === "straight") edgeStyle = savedEdgeStyle;
} catch (e) {}
const network = new vis.Network(document.getElementById("graph"), { nodes, edges }, {
  ...(flow ? FLOW_OPTS : FREE_OPTS),
  nodes: { shape: nodeShape, font: { color: "#e8e8ea", size: 12, face: "Menlo, monospace" },
           // Do NOT set `scaling` here. vis rewrites any scaling object we
           // pass down, and the label comes out with a NaN font size: every
           // box then measures 0px of text and renders empty at every zoom.
           // The label draw threshold is dealt with after construction.
           color: { border: "#5a83b8", background: "#1e2129",
                    highlight: { border: "#ffffff", background: "#2c4a6e" } },
           shapeProperties: { borderRadius: 6 }, margin: 8 },
  // Keep edge labels transparent. Opaque plates become mysterious blank
  // rectangles when several lines cross or a label is clipped by zoom.
  edges: { arrows: "to", font: { color: "#9a9daa", size: 9, strokeWidth: 0,
                                 background: "transparent" },
           smooth: edgeStyle === "curve"
             ? { type: "cubicBezier", forceDirection: "horizontal", roundness: 0.4 } : false },
  interaction: { hover: !largeGraph, hideEdgesOnDrag: largeGraph,
                 hideEdgesOnZoom: largeGraph },
});
const QUICK_CAMERA = { duration: 220, easingFunction: "easeInOutQuad" };
if (!flow) {
  network.once("stabilizationIterationsDone", function () {
    network.setOptions({ physics: false });
    network.redraw();
  });
}

// Keep node names visible at Fit, including large graphs. The overview already
// skips edge labels and hover redraws there; suppressing node text as well
// leaves a canvas of anonymous boxes. Do not set scaling in network options:
// vis rewrites it and can turn the measured font size into NaN.
network.on("beforeDrawing", function () {
  for (const id in network.body.nodes) {
    const o = network.body.nodes[id].options;
    if (o && o.scaling && o.scaling.label) o.scaling.label.drawThreshold = 0;
  }
});
network.redraw();

// -------------------------------------- how tall the header really is
// Everything fixed below the bar is positioned off --hdr rather than a
// constant, because the bar is one row or two depending on how much of
// it fits. Measuring beats guessing: the legend, the graph chips and
// the button labels all take their width from the data.
const headerEl = document.getElementById("header");
const syncHeaderHeight = () =>
  document.documentElement.style.setProperty("--hdr", headerEl.offsetHeight + "px");
new ResizeObserver(syncHeaderHeight).observe(headerEl);
syncHeaderHeight();

// ------------------------------------- header legend (click = filter)
const hiddenTypes = new Set();
const hiddenPreds = new Set();
const hiddenGraphs = new Set();
// Which nodes a filter leaves standing. Separate from the update below
// because the *camera* wants the answer too, and asking twice is how the
// two drift apart.
function visibleNodes() {
  return ids.filter(id => {
    const meta = NODES_META[id] || {};
    const byType = meta.type && hiddenTypes.has(meta.type);
    const byGraph = nodeGraphs[id] && [...nodeGraphs[id]].every(g => hiddenGraphs.has(g));
    return !(byType || byGraph);
  });
}
let framed = visibleNodes().join("\\u0000");
let focusCenter = null;
let focusNodes = null;
let queryHits = null;
let queryNodes = null;
// A two-hop default keeps a click on a large graph local and responsive.
// Clearing the input still restores the full connected neighborhood.
let focusDepth = largeGraph ? 2 : Infinity;
const focusDepthInput = document.getElementById("focus-depth");
if (largeGraph) focusDepthInput.value = "2";
const unfocusButton = document.getElementById("btn-unfocus");
const workflowButton = document.getElementById("btn-workflow");
const workflowPicker = document.getElementById("workflow-picker");
const workflowSearch = document.getElementById("workflow-search");
const workflowTagFilterEl = document.getElementById("workflow-tag-filter");
const workflowList = document.getElementById("workflow-list");
const workflowResultsCount = document.getElementById("workflow-results-count");
const workflowMore = document.getElementById("workflow-more");
const workflowContextInput = document.getElementById("workflow-context");
const workflowPickerHint = document.getElementById("workflow-picker-hint");
let workflowMode = false;
let workflowNodes = null;
let workflowOriginalPositions = null;
let workflowPlacedNodes = new Set();
let selectedWorkflow = null;
let showWorkflowContext = false;
workflowButton.hidden = WORKFLOW_PREDICATES.length === 0 || !WORKFLOW_MEMBERSHIP_PREDICATE;
function focusedNodesFrom(centers, depth) {
  const allowedNodes = new Set(visibleNodes());
  const reached = new Set([...centers].filter(id => allowedNodes.has(id)));
  const distance = new Map([...reached].map(id => [id, 0]));
  const adjacency = new Map();
  for (const t of TRIPLES) {
    if (hiddenPreds.has(t.p) || (t.graph && hiddenGraphs.has(t.graph)) ||
        !allowedNodes.has(t.s) || !allowedNodes.has(t.o)) continue;
    (adjacency.get(t.s) ?? (adjacency.set(t.s, []), adjacency.get(t.s))).push(t.o);
    (adjacency.get(t.o) ?? (adjacency.set(t.o, []), adjacency.get(t.o))).push(t.s);
  }
  const queue = [...reached];
  for (let i = 0; i < queue.length; i++) {
    const here = queue[i], d = distance.get(here);
    if (d >= depth) continue;
    for (const next of adjacency.get(here) || []) {
      if (reached.has(next)) continue;
      reached.add(next); distance.set(next, d + 1); queue.push(next);
    }
  }
  return reached;
}
function focusedNodes(center, depth) { return focusedNodesFrom([center], depth); }
function applyFocusStyles() {
  const active = workflowMode ? workflowNodes : (focusNodes || queryNodes);
  const visible = workflowMode ? new Set(visibleNodes()) : null;
  const light = document.body.classList.contains("light"), th = THEMES[light ? "light" : "dark"];
  const contextGraph = workflowMode ? workflowContextGraph(active) : { nodes: new Set(), edges: new Set() };
  const overview = largeGraph && !active;
  const dim = workflowMode && !showWorkflowContext
    ? "rgba(125,130,140,0.08)" : "rgba(125,130,140,0.22)";
  nodes.update(ids.map(name => {
    const n = nodes.get(nodeIds.get(name)), ev = n.shape === "diamond";
    const base = themeColor(NODE_TYPES[(NODES_META[name] || {}).type] || "#5a83b8", light);
    const inFocus = !active || active.has(name);
    const inContext = contextGraph.nodes.has(name);
    return { id: n.id,
      // A workflow view is a focused process diagram, not a faded overview.
      // Keeping unrelated nodes mounted makes them show through the selected
      // steps as ghost boxes, especially after hierarchical layout settles.
      ...(workflowMode ? { hidden: !visible.has(name) || !(inFocus || inContext) } : {}),
      color: inFocus || inContext
        ? { border: ev ? "#f74f4f" : base, background: ev ? th.evBg : th.nodeBg,
            highlight: { border: th.hlBorder, background: th.hlBg } }
        : { border: dim, background: dim, highlight: { border: dim, background: dim } },
      borderWidth: inContext ? 3 : (eventsOf[name] ? 3 : (light ? 2 : 1)),
      shadow: { enabled: (inFocus || inContext) && (!largeGraph || !!active),
        color: inContext ? (ev ? "rgba(247,79,79,0.92)" : base)
          : (ev ? "rgba(247,79,79,0.72)" : th.hlBorder),
        size: inContext ? 24 : 16, x: 0, y: 0 },
      font: { ...(n.font || {}), color: inFocus || inContext ? (ev ? th.evFont : th.font) : dim } };
  }));
  edges.update(TRIPLES.map((t, i) => {
    const sequenceEdge = workflowMode && active && WORKFLOW_PREDICATES.includes(t.p) &&
      active.has(t.s) && active.has(t.o);
    const workflowContext = workflowMode && !sequenceEdge && contextGraph.edges.has(i);
    const inFocus = workflowMode ? sequenceEdge
      : !active || (active.has(t.s) && active.has(t.o));
    const event = isEventTriple(t);
    const color = inFocus || workflowContext ? themeColor(PREDICATES[t.p], light) : dim;
    const font = { ...(edges.get(i).font || {}),
      background: "transparent", vadjust: inFocus ? -9 : 0,
      color: inFocus ? (event ? EVENT_EDGE_FONT[light ? "light" : "dark"] : th.edgeFont)
        : workflowContext ? th.edgeFont : dim };
    // Direction is conveyed by the left-to-right layout and NEXT_STEP label.
    // vis-network's middle marker still overlaps labels at common zoom levels.
    const showDetail = !largeGraph || (!overview && (inFocus || workflowContext));
    return { id: i, arrows: workflowMode || !showDetail ? { to: { enabled: false } } : "to",
      label: showDetail ? edgeLabels[i] : "",
      smooth: edgeStyle === "curve" && showDetail
        ? { type: "cubicBezier", forceDirection: "horizontal", roundness: 0.4 } : false,
      width: event ? (light ? 2.6 : 2) : (light ? 1.8 : 1),
      color: { color, highlight: inFocus ? th.edgeHl : dim,
               hover: inFocus || workflowContext ? color : dim },
      shadow: !largeGraph && (inFocus || workflowContext), font };
  }));
}
function updateFocus() {
  focusNodes = focusCenter === null ? null : focusedNodes(focusCenter, focusDepth);
  queryNodes = queryHits === null ? null : focusedNodesFrom(queryHits, focusDepth);
  if (workflowMode) applyWorkflowLayout();
  else workflowNodes = null;
  const wholeGraph = focusCenter === null && !workflowMode && queryHits === null;
  unfocusButton.hidden = wholeGraph;
  unfocusButton.textContent = uiJa ? "← 全体に戻る" : "← Back to whole graph";
  const status = document.getElementById("focus-status");
  status.textContent = workflowMode && selectedWorkflow
    ? (uiJa ? "選択中: " : "Selected: ") + (NODES_META[selectedWorkflow]?.label || selectedWorkflow)
    : focusCenter !== null
      ? (uiJa ? "選択中: " : "Selected: ") + (NODES_META[focusCenter]?.label || focusCenter)
      : queryHits !== null
        ? (uiJa ? `SPARQL結果: ${queryHits.size}ノードを起点に${queryNodes.size}ノード表示中`
          : `SPARQL result: ${queryNodes.size} nodes within range of ${queryHits.size} matches`)
      : (uiJa ? "グラフ全体を表示中" : "Showing the whole graph");
  applyFocusStyles();
}
function startFocus(id) { focusCenter = id; updateFocus(); }
function workflowDefinitions() {
  const shown = new Set(visibleNodes()), definitions = new Map();
  for (const t of TRIPLES) {
    if (t.p !== WORKFLOW_MEMBERSHIP_PREDICATE || (t.graph && hiddenGraphs.has(t.graph)) || !shown.has(t.o)) continue;
    if (!definitions.has(t.s)) definitions.set(t.s, new Set());
    definitions.get(t.s).add(t.o);
  }
  return [...definitions].map(([id, steps]) => {
    const meta = NODES_META[id] || {}, rawTags = meta.tags;
    const tags = Array.isArray(rawTags) ? rawTags.map(String) : rawTags == null ? [] : [String(rawTags)];
    const rawFacets = meta.workflow_facets;
    const facets = Array.isArray(rawFacets) ? rawFacets.filter(f => f && f.label != null)
      .map(f => ({ label: String(f.label), values: (Array.isArray(f.values) ? f.values : [f.values])
        .filter(v => v != null).map(String) })).filter(f => f.values.length) : [];
    const label = meta.label ? String(meta.label) : id;
    const summary = meta.summary ? String(meta.summary) : "";
    return { id, label,
      summary, steps, tags, facets,
      searchText: [label, id, summary, ...tags,
        ...facets.flatMap(f => [f.label, ...f.values])].join(" ").toLocaleLowerCase() };
  }).sort((a, b) => a.label.localeCompare(b.label));
}
// Retain the full catalog for layout. The picker derives its choices from
// current graph and node-type filters, which can change after page load.
const WORKFLOW_CATALOG = workflowDefinitions();
const WORKFLOW_PAGE_SIZE = 8;
let workflowResultLimit = WORKFLOW_PAGE_SIZE;
function renderWorkflowPicker() {
  const definitions = workflowDefinitions();
  const tags = [...new Set(definitions.flatMap(w => w.tags))].sort();
  const previousTag = workflowTagFilterEl.value;
  workflowTagFilterEl.replaceChildren(new Option(uiJa ? "すべて" : "All", ""));
  for (const tag of tags) workflowTagFilterEl.add(new Option(displayWorkflowTag(tag), tag));
  if (tags.includes(previousTag)) workflowTagFilterEl.value = previousTag;
  else workflowTagFilterEl.value = "";
  workflowPickerHint.textContent = workflowMode
    ? (uiJa ? `「${(NODES_META[selectedWorkflow] || {}).label || selectedWorkflow}」を表示中です。別のワークフローを選ぶと切り替わります。`
      : `Showing "${(NODES_META[selectedWorkflow] || {}).label || selectedWorkflow}". Choose another workflow to switch.`)
    : focusCenter !== null
      ? (uiJa ? "ノードにフォーカス中です。ワークフローを選ぶと、選んだ工程列の表示に切り替わります。"
        : "A node is selected. Choose a workflow to show its steps.")
      : (uiJa ? "全体表示中です。選ぶと、そのワークフローの工程列に切り替わります。"
        : "Showing the whole graph. Choose a workflow to show its steps.");
  const term = workflowSearch.value.trim().toLocaleLowerCase();
  const filterTag = workflowTagFilterEl.value;
  const matching = definitions.filter(w => (!filterTag || w.tags.includes(filterTag)) &&
    (!term || w.searchText.includes(term)));
  const shown = matching.slice(0, workflowResultLimit);
  workflowList.replaceChildren();
  if (!matching.length) {
    const empty = document.createElement("div"); empty.className = "hint";
    empty.textContent = uiJa ? "一致するワークフローはありません" : "No matching workflows";
    workflowList.appendChild(empty);
  }
  workflowResultsCount.textContent = matching.length
    ? (uiJa ? `${matching.length}件中 ${shown.length}件を表示`
      : `Showing ${shown.length} of ${matching.length}`) : (uiJa ? "0件" : "0 workflows");
  workflowMore.hidden = shown.length >= matching.length;
  workflowMore.textContent = uiJa
    ? `さらに表示（${Math.min(WORKFLOW_PAGE_SIZE, matching.length - shown.length)}件）`
    : `Show ${Math.min(WORKFLOW_PAGE_SIZE, matching.length - shown.length)} more`;
  for (const workflow of shown) {
    const option = document.createElement("button");
    option.type = "button"; option.className = "workflow-option";
    option.classList.toggle("selected", selectedWorkflow === workflow.id);
    option.textContent = workflow.label + " · " + workflow.steps.size + (uiJa ? "工程" : " steps");
    if (workflow.summary) {
      const summary = document.createElement("span");
      summary.className = "workflow-summary"; summary.textContent = workflow.summary;
      option.appendChild(summary);
    }
    if (workflow.facets.length) {
      const facets = document.createElement("span");
      facets.className = "workflow-facets";
      facets.textContent = workflow.facets.map(f => f.label + ": " + f.values.join("、")).join(" · ");
      option.appendChild(facets);
    }
    const tags = document.createElement("small");
    tags.textContent = workflow.tags.length
      ? (uiJa ? "分類: " : "Tags: ") + workflow.tags.map(displayWorkflowTag).join(" · ")
      : (uiJa ? "分類タグなし" : "No tags");
    option.appendChild(tags);
    option.onclick = () => {
      focusCenter = null; focusNodes = null;
      queryHits = null;
      selectedWorkflow = workflow.id; workflowMode = true;
      // Start with the ordered process only. Context assets are optional:
      // showing every table/tool edge by default makes shared assets draw
      // long diagonals across the workflow and hides the main sequence.
      showWorkflowContext = false;
      if (workflowContextInput) workflowContextInput.checked = false;
      workflowPicker.hidden = true; workflowButton.classList.add("on");
      workflowButton.setAttribute("aria-expanded", "false");
      workflowButton.setAttribute("aria-pressed", "true");
      updateFocus(); refreshVisibility(true);
      network.fit({ nodes: workflowFrameIds(), animation: QUICK_CAMERA });
    };
    workflowList.appendChild(option);
  }
}
function displayWorkflowTag(tag) {
  const [rawCategory, ...rawValue] = String(tag).split(":");
  if (!rawValue.length) return String(tag);
  const category = (uiJa ? {domain: "領域", saas: "SaaS", platform: "基盤"}
    : {domain: "Domain", saas: "SaaS", platform: "Platform"})[rawCategory.toLowerCase()] || rawCategory;
  return `${category}: ${rawValue.join(":")}`;
}
const WORKFLOW_ASSET_TYPES = new Set([
  "dbt_model", "model", "table", "view", "dataset", "warehouse_table",
  "semantic_view", "materialized_view"
]);
function workflowContextTier(name) {
  const type = String((NODES_META[name] || {}).type || "").toLowerCase();
  if (type === "tool") return 1;
  if (type === "dbt_model" || type === "model") return 2;
  if (type === "platform" || type === "warehouse") return 3;
  if (WORKFLOW_ASSET_TYPES.has(type)) return 4;
  return 1;
}
function workflowContextGraph(active = workflowNodes) {
  const nodes = new Set(), direct = new Set(), edges = new Set(), byStep = new Map();
  if (!workflowMode || !showWorkflowContext || !active) return { nodes, edges, byStep };
  const allowed = new Set(visibleNodes());
  const permitted = t => !WORKFLOW_PREDICATES.includes(t.p) &&
    t.p !== WORKFLOW_MEMBERSHIP_PREDICATE && !hiddenPreds.has(t.p) &&
    !(t.graph && hiddenGraphs.has(t.graph));
  TRIPLES.forEach((t, i) => {
    if (!permitted(t)) return;
    const step = active.has(t.s) ? t.s : active.has(t.o) ? t.o : null;
    const other = step === t.s ? t.o : step === t.o ? t.s : null;
    if (step === null || active.has(other) || !allowed.has(other)) return;
    direct.add(other); nodes.add(other); edges.add(i);
    if (!byStep.has(step)) byStep.set(step, new Set());
    byStep.get(step).add(other);
  });
  // A workflow step can point at its dbt model. Include that model's own
  // runtime and materialized objects as nested context, keeping real graph
  // edges so the lineage can be inspected instead of inferred from labels.
  const models = new Set([...direct].filter(name => {
    const type = String((NODES_META[name] || {}).type || "").toLowerCase();
    return type === "dbt_model" || type === "model";
  }));
  if (models.size) TRIPLES.forEach((t, i) => {
    if (!permitted(t)) return;
    const model = models.has(t.s) ? t.s : models.has(t.o) ? t.o : null;
    const other = model === t.s ? t.o : model === t.o ? t.s : null;
    if (model === null || active.has(other) || !allowed.has(other)) return;
    nodes.add(other); edges.add(i);
    for (const [step, children] of byStep) if (children.has(model)) children.add(other);
  });
  return { nodes, edges, byStep };
}
function applyWorkflowLayout() {
  if (!workflowMode || !selectedWorkflow) { workflowNodes = null; return; }
  const workflow = WORKFLOW_CATALOG.find(w => w.id === selectedWorkflow);
  workflowNodes = workflow ? workflow.steps : null;
  if (!workflowNodes || !workflowNodes.size) return;
  if (!workflowOriginalPositions) {
    workflowOriginalPositions = new Map(ids.map(id => [id, network.getPosition(nodeIds.get(id))]));
  }
  // Work out columns from this workflow's induced order graph. Using the
  // whole graph lets unrelated NEXT_STEP links push the first step offscreen.
  const next = new Map([...workflowNodes].map(id => [id, []]));
  const prev = new Map([...workflowNodes].map(id => [id, []]));
  const indegree = new Map([...workflowNodes].map(id => [id, 0]));
  for (const t of TRIPLES) {
    if (WORKFLOW_PREDICATES.includes(t.p) && workflowNodes.has(t.s) && workflowNodes.has(t.o)) {
      next.get(t.s).push(t.o); prev.get(t.o).push(t.s);
      indegree.set(t.o, indegree.get(t.o) + 1);
    }
  }
  const levels = new Map([...workflowNodes].map(id => [id, 1]));
  const queue = [...workflowNodes].filter(id => indegree.get(id) === 0);
  for (let i = 0; i < queue.length; i++) {
    const here = queue[i];
    for (const there of next.get(here)) {
      levels.set(there, Math.max(levels.get(there), levels.get(here) + 1));
      indegree.set(there, indegree.get(there) - 1);
      if (indegree.get(there) === 0) queue.push(there);
    }
  }
  // Give each column one x coordinate. A single incoming/outgoing path stays
  // level; branches spread vertically and converging paths return to center.
  const membershipOrder = new Map();
  for (const t of TRIPLES) {
    if (t.p === WORKFLOW_MEMBERSHIP_PREDICATE && t.s === selectedWorkflow) {
      membershipOrder.set(t.o, Number(t.order) || 0);
    }
  }
  const columns = new Map();
  for (const id of workflowNodes) {
    const level = levels.get(id);
    if (!columns.has(level)) columns.set(level, []);
    columns.get(level).push(id);
  }
  const y = new Map();
  for (const [level, column] of [...columns].sort((a, b) => a[0] - b[0])) {
    column.sort((a, b) => (membershipOrder.get(a) || 0) - (membershipOrder.get(b) || 0) || a.localeCompare(b));
    const parentY = id => {
      const known = prev.get(id).map(p => y.get(p)).filter(v => v !== undefined);
      return known.length ? known.reduce((sum, value) => sum + value, 0) / known.length : 0;
    };
    const center = column.reduce((sum, id) => sum + parentY(id), 0) / column.length;
    column.forEach((id, index) => y.set(id, center + (index - (column.length - 1) / 2) * 220));
  }
  network.setOptions({ layout: { hierarchical: { enabled: false } }, physics: { enabled: false } });
  const placements = new Map([...workflowNodes].map(id => [id,
    { x: (levels.get(id) - 1) * 260, y: y.get(id) || 0 }]));
  // Put linked tools/data in a secondary lane beneath the ordered process.
  // They stay ordinary graph nodes and keep their real predicates, but never
  // participate in the left-to-right workflow columns.
  if (showWorkflowContext) {
    const context = workflowContextGraph();
    const steps = [...context.byStep.keys()].sort((a, b) => levels.get(a) - levels.get(b) || a.localeCompare(b));
    for (const step of steps) {
      const connected = [...context.byStep.get(step)].sort((a, b) =>
        workflowContextTier(a) - workflowContextTier(b) || a.localeCompare(b));
      const tierRows = new Map();
      for (const id of connected) {
        if (placements.has(id)) continue;
        const tier = workflowContextTier(id);
        const index = tierRows.get(tier) || 0;
        tierRows.set(tier, index + 1);
        placements.set(id, { x: (levels.get(step) - 1) * 260,
          y: (y.get(step) || 0) + 155 + (tier - 1) * 105 + index * 86 });
      }
    }
  }
  // Restore nodes placed by the previous workflow, so switching workflows
  // or hiding the context lane cannot leave stray nodes in its old lane.
  const updates = [];
  for (const id of workflowPlacedNodes) if (!placements.has(id)) {
    const position = workflowOriginalPositions.get(id);
    if (position) updates.push({ id: nodeIds.get(id), x: position.x, y: position.y, fixed: false });
  }
  for (const [id, position] of placements) updates.push({ id: nodeIds.get(id),
    x: position.x, y: position.y, fixed: { x: true, y: true } });
  nodes.update(updates);
  workflowPlacedNodes = new Set(placements.keys());
}
function workflowFrameIds() {
  const frame = new Set(workflowNodes || []);
  for (const id of workflowContextGraph().nodes) frame.add(id);
  return visualIds([...frame]);
}
workflowButton.onclick = () => {
  workflowPicker.hidden = !workflowPicker.hidden;
  workflowButton.setAttribute("aria-expanded", String(!workflowPicker.hidden));
  if (!workflowPicker.hidden) renderWorkflowPicker();
};
document.getElementById("workflow-picker-close").onclick = () => {
  workflowPicker.hidden = true;
  workflowButton.setAttribute("aria-expanded", "false");
};
workflowSearch.addEventListener("input", () => {
  workflowResultLimit = WORKFLOW_PAGE_SIZE;
  renderWorkflowPicker();
});
workflowTagFilterEl.addEventListener("change", () => {
  workflowResultLimit = WORKFLOW_PAGE_SIZE;
  renderWorkflowPicker();
});
workflowMore.addEventListener("click", () => {
  workflowResultLimit += WORKFLOW_PAGE_SIZE;
  renderWorkflowPicker();
});
if (workflowContextInput) workflowContextInput.addEventListener("change", () => {
  showWorkflowContext = workflowContextInput.checked;
  refreshVisibility();
  if (workflowMode) network.fit({ nodes: workflowFrameIds(), animation: QUICK_CAMERA });
});
function clearFocus() {
  const wasQuery = queryHits !== null;
  network.unselectAll();
  closePanel();
  if (workflowOriginalPositions) {
    nodes.update(ids.map(id => {
      const position = workflowOriginalPositions.get(id);
      return { id: nodeIds.get(id), x: position && position.x, y: position && position.y,
        fixed: false };
    }));
    workflowOriginalPositions = null;
  }
  focusCenter = null; focusNodes = null; workflowNodes = null; queryHits = null; queryNodes = null;
  workflowPlacedNodes = new Set();
  workflowMode = false; selectedWorkflow = null; showWorkflowContext = false;
  workflowContextInput.checked = false; workflowPicker.hidden = true;
  workflowButton.classList.remove("on"); workflowButton.setAttribute("aria-pressed", "false");
  workflowButton.setAttribute("aria-expanded", "false");
  nodes.update(ids.map(id => ({ id: nodeIds.get(id), level: levelOf(id) })));
  // The large free graph has already settled. Restarting its solver here
  // makes a simple return from a workflow freeze the entire canvas.
  network.setOptions(flow ? FLOW_OPTS : (largeGraph
    ? { ...FREE_OPTS, physics: { enabled: false } } : FREE_OPTS));
  refreshVisibility();
  updateFocus();
  const shown = visibleNodes();
  if (shown.length && !wasQuery) network.fit({ nodes: visualIds(shown), animation: QUICK_CAMERA });
}
focusDepthInput.addEventListener("input", () => {
  const value = focusDepthInput.value.trim();
  focusDepth = value === "" ? Infinity : Math.max(0, Math.floor(Number(value)));
  if (focusCenter !== null || workflowMode || queryHits !== null) {
    updateFocus();
    if (queryHits !== null) refreshVisibility(true);
  }
});
unfocusButton.onclick = clearFocus;
function refreshVisibility(focusAlreadyUpdated = false, fitVisible = true) {
  if (workflowMode && selectedWorkflow &&
      !workflowDefinitions().some(workflow => workflow.id === selectedWorkflow)) {
    const pickerWasOpen = !workflowPicker.hidden;
    clearFocus();
    if (pickerWasOpen) {
      workflowPicker.hidden = false;
      workflowButton.setAttribute("aria-expanded", "true");
      renderWorkflowPicker();
    }
    return;
  }
  if (queryHits !== null) queryNodes = focusedNodesFrom(queryHits, focusDepth);
  const workflowContext = workflowContextGraph();
  const workflowKeep = new Set(workflowNodes || []);
  for (const id of workflowContext.nodes) workflowKeep.add(id);
  const shown = visibleNodes().filter(id => workflowMode
    ? workflowKeep.has(id)
    : queryNodes === null || queryNodes.has(id));
  const keep = new Set(shown);
  nodes.update(ids.map(id => ({ id: nodeIds.get(id), hidden: !keep.has(id) })));
  const contextEdges = workflowContext.edges;
  edges.update(TRIPLES.map((t, i) => {
    const filtered = hiddenPreds.has(t.p) || (t.graph && hiddenGraphs.has(t.graph));
    const sequence = workflowNodes && WORKFLOW_PREDICATES.includes(t.p) &&
      workflowNodes.has(t.s) && workflowNodes.has(t.o);
    const context = contextEdges.has(i);
    return { id: i, hidden: !!(filtered || !keep.has(t.s) || !keep.has(t.o) ||
      (workflowMode && !sequence && !context)) };
  }));
  // Frame what is left. Hiding five sixths of a workspace used to leave
  // the remainder as a speck in whichever corner the layout had put it,
  // at the zoom chosen for the whole graph — so the answer to what you
  // just clicked was off screen until you found `Fit`. Moving the camera
  // when nothing moved would be the jarring kind of help, though, and a
  // predicate toggle hides edges only, so the visible set is compared
  // before anything is re-framed.
  const sig = shown.join("\\u0000");
  if (fitVisible && sig !== framed && shown.length) {
    network.fit({ nodes: visualIds(shown), animation: QUICK_CAMERA });
  }
  framed = sig;
  if (!workflowPicker.hidden) renderWorkflowPicker();
  if (!focusAlreadyUpdated && (focusCenter !== null || workflowMode || queryHits !== null)) updateFocus();
}
const legend = document.getElementById("legend");
const typeEls = Object.create(null);
function setTypeHidden(ty, off) {   // reused by per-label clicks and the all/none controls
  off ? hiddenTypes.add(ty) : hiddenTypes.delete(ty);
  const el = typeEls[ty];
  el.classList.toggle("off", off);
  el.setAttribute("aria-checked", String(!off));
  el.querySelector("i").innerHTML = off ? "" : "&#10003;";
}
for (const [ty, color] of Object.entries(NODE_TYPES)) {
  const el = document.createElement("span");
  el.className = "lg toggle";
  el.tabIndex = 0; el.setAttribute("role", "checkbox");
  el.setAttribute("aria-checked", "true");
  el.title = `show/hide ${ty} nodes`;
  el.innerHTML = `<i style="border-color:${color};color:${color}">&#10003;</i>${esc(ty)}`;
  el.onclick = () => { setTypeHidden(ty, !hiddenTypes.has(ty)); refreshVisibility(); };
  el.onkeydown = event => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault(); el.click();
    }
  };
  typeEls[ty] = el;
  legend.appendChild(el);
}
for (const [p, color] of Object.entries(PREDICATES)) {
  const el = document.createElement("span");
  el.className = "lg toggle";
  el.tabIndex = 0; el.setAttribute("role", "checkbox");
  el.setAttribute("aria-checked", "true");
  const r = RULES[p] || {};
  const description = r.description ? String(r.description) : "";
  const descriptionJa = r.description_ja ? String(r.description_ja) : "";
  el.setAttribute("aria-label", [p, descriptionJa, description].filter(Boolean).join(": "));
  const shape = RULE_ORDER.filter(k => (r[k] || []).length)
    .map(k => `${k}: ${r[k].join(", ")}`).join("\\n");
  el.title = `show/hide ${p} edges` + (shape ? `\\n\\n${shape}` : "");
  el.innerHTML = `<b style="background:${color}"></b><span class="relation-text">`
    + `<span class="relation-name">${esc(p)}</span>`
    + (descriptionJa ? `<span class="relation-description">${esc(descriptionJa)}</span>` : "")
    + (description ? `<span class="relation-description">${esc(description)}</span>` : "")
    + `</span>`;
  el.onclick = () => {
    hiddenPreds.has(p) ? hiddenPreds.delete(p) : hiddenPreds.add(p);
    el.classList.toggle("off", hiddenPreds.has(p));
    el.setAttribute("aria-checked", String(!hiddenPreds.has(p)));
    refreshVisibility();
  };
  el.onkeydown = event => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault(); el.click();
    }
  };
  document.getElementById("nav-relations-list").appendChild(el);
}
// select-all / clear for the node-type checkboxes above (predicate bars are left alone)
const typeNames = Object.keys(NODE_TYPES);
if (typeNames.length) {
  const ctl = document.getElementById("legend-ctl");
  ctl.style.display = "flex";
  const mk = (label, off, title) => {
    const b = document.createElement("button");
    b.id = off ? "type-select-none" : "type-select-all";
    b.className = "selbtn"; b.textContent = label; b.title = title;
    b.onclick = () => { typeNames.forEach(ty => setTypeHidden(ty, off)); refreshVisibility(); };
    ctl.appendChild(b);
  };
  mk("all", false, "show all node types");
  mk("none", true, "hide all node types");
}
// ------------------------------------------------- workspace graph filter
const graphChips = Object.create(null);
function setGraphHidden(g, hidden) {   // reused by per-chip clicks and the all/none controls
  hidden ? hiddenGraphs.add(g) : hiddenGraphs.delete(g);
  graphChips[g].classList.toggle("active", !hidden);
  graphChips[g].setAttribute("aria-checked", String(!hidden));
  document.getElementById("graph-filter-count").textContent =
    `${gnames.length - hiddenGraphs.size}/${gnames.length}`;
}
if (gnames.length > 0) {
  document.getElementById("graph-filter-count").textContent = `${gnames.length}/${gnames.length}`;
  const bar = document.getElementById("graphbar");
  bar.style.display = "flex";
  const tag = document.createElement("span");
  tag.id = "workspace-filter-label";
  tag.className = "lg"; tag.textContent = "workspace:";
  tag.title = "this view is a workspace: a read-only union of member graphs — click a chip to show/hide one";
  bar.appendChild(tag);
  for (const g of gnames) {
    const chip = document.createElement("button");
    chip.className = "btn active";
    chip.setAttribute("role", "checkbox");
    chip.setAttribute("aria-checked", "true");
    chip.title = `show/hide member graph "${g}"`;
    chip.innerHTML = `<b style="display:inline-block;width:9px;height:9px;border-radius:5px;background:${GRAPHS[g]};margin-right:6px;vertical-align:middle"></b>${esc(g)}`;
    chip.onclick = () => { setGraphHidden(g, !hiddenGraphs.has(g)); refreshVisibility(); };
    graphChips[g] = chip;
    bar.appendChild(chip);
  }
  const mk = (label, hidden, title) => {
    const b = document.createElement("button");
    b.id = hidden ? "workspace-select-none" : "workspace-select-all";
    b.className = "selbtn"; b.textContent = label; b.title = title;
    b.style.marginLeft = label === "all" ? "6px" : "0";
    b.onclick = () => { gnames.forEach(g => setGraphHidden(g, hidden)); refreshVisibility(); };
    bar.appendChild(b);
  };
  mk("all", false, "show all member graphs");
  mk("none", true, "hide all member graphs");
  document.getElementById("sparql").style.top = "94px";
}
// ---------------------------------------------------------- theme toggle
const THEMES = {
  dark:  { font: "#e8e8ea", nodeBg: "#1e2129", edgeFont: "#9a9daa", hlBg: "#2c4a6e", bg: "#14161b",
           hlBorder: "#ffffff", edgeHl: "#ffffff", evFont: "#f0a0a0", evBg: "#3a1f1f" },
  light: { font: "#101827", nodeBg: "#d5dee9", edgeFont: "#253247", hlBg: "#c9d9ed", bg: "#edf1f6",
           hlBorder: "#365f9c", edgeHl: "#253346", evFont: "#a12720", evBg: "#f3d8d8" },
};
// The dark palette is vivid on charcoal but too pale on a light canvas.
// Blend graph strokes toward slate only in light mode; predicate identity
// and the underlying data stay the same across themes.
function themeColor(color, light) {
  if (!light || !/^#[0-9a-f]{6}$/i.test(color || "")) return color;
  const target = [36, 52, 71], amount = 0.48;
  const channels = [1, 3, 5].map((at, i) => Math.round(
    parseInt(color.slice(at, at + 2), 16) * (1 - amount) + target[i] * amount));
  return "#" + channels.map(v => v.toString(16).padStart(2, "0")).join("");
}
function applyTheme(name, persist = true) {
  const th = THEMES[name];
  document.body.classList.toggle("light", name === "light");
  // vis caches the style of selected elements: deselect, restyle, reselect
  const sel = network.getSelection();
  network.unselectAll();
  network.setOptions({ nodes: { font: { color: th.font } },
                       edges: { font: { color: th.edgeFont, background: th.bg } } });
  // An event edge carries its own font colour, so the options above do not
  // reach it. Merge rather than replace — the lane (vadjust) lives there too.
  if (eventEdgeIds.length) edges.update(eventEdgeIds.map(id => {
    const f = Object.assign({}, edges.get(id).font);
    f.color = EVENT_EDGE_FONT[name];
    return { id, font: f };
  }));
  nodes.update(nodes.get().map(n => {
    const ev = n.shape === "diamond";
    const c = n.color || {};
    return { id: n.id,
             font: { ...(n.font || {}), color: ev ? th.evFont : th.font },
             color: { ...c, background: ev ? th.evBg : th.nodeBg,
                      highlight: { border: th.hlBorder, background: th.hlBg } } };
  }));
  edges.update(TRIPLES.map((t, i) => ({
    id: i, color: { color: themeColor(PREDICATES[t.p], name === "light"), highlight: th.edgeHl } })));
  applyFocusStyles();
  network.setSelection(sel);
  if (persist) { try { localStorage.setItem("trikedb-theme", name); } catch (e) {} }
  updateThemeButton();
}
function updateThemeButton() {
  const themeButton = document.getElementById("btn-theme");
  const name = document.body.classList.contains("light") ? "light" : "dark";
  const nextTheme = name === "light" ? "dark" : "light";
  themeButton.textContent = uiJa ? (nextTheme === "dark" ? "ダーク" : "ライト") : nextTheme;
  themeButton.title = uiJa
    ? (nextTheme === "dark" ? "ダーク表示に切り替える" : "ライト表示に切り替える")
    : `switch to ${nextTheme} mode`;
}
document.getElementById("btn-theme").onclick = () =>
  applyTheme(document.body.classList.contains("light") ? "dark" : "light");
function updateShapeButton() {
  const button = document.getElementById("btn-shape");
  const next = nodeShape === "box" ? "circle" : "box";
  const label = uiJa
    ? (next === "circle" ? "ノードを丸にする" : "ノードを四角にする")
    : `Switch node shape to ${next}`;
  button.textContent = nodeShape === "box" ? "□" : "○";
  button.title = label;
  button.setAttribute("aria-label", label);
  button.setAttribute("aria-pressed", String(nodeShape === "circle"));
}
document.getElementById("btn-shape").onclick = () => {
  nodeShape = nodeShape === "box" ? "circle" : "box";
  network.setOptions({ nodes: { shape: nodeShape } });
  try { localStorage.setItem("trikedb-node-shape", nodeShape); } catch (e) {}
  updateShapeButton();
};
updateShapeButton();
function updateEdgeStyleButton() {
  const button = document.getElementById("btn-edge-style");
  const next = edgeStyle === "curve" ? "straight" : "curve";
  const label = uiJa
    ? (next === "straight" ? "エッジを直線にする" : "エッジを曲線にする")
    : `Switch edges to ${next === "straight" ? "straight lines" : "curves"}`;
  button.textContent = uiJa ? (edgeStyle === "curve" ? "曲線" : "直線") : edgeStyle;
  button.title = label;
  button.setAttribute("aria-label", label);
  button.setAttribute("aria-pressed", String(edgeStyle === "straight"));
}
document.getElementById("btn-edge-style").onclick = () => {
  edgeStyle = edgeStyle === "curve" ? "straight" : "curve";
  const smooth = edgeStyle === "curve"
    ? { type: "cubicBezier", forceDirection: "horizontal", roundness: 0.4 } : false;
  network.setOptions({ edges: { smooth } });
  edges.update(TRIPLES.map((t, i) => ({
    id: i, smooth: edgeStyle === "curve"
      ? { type: "cubicBezier", forceDirection: "horizontal", roundness: 0.4 } : false,
  })));
  try { localStorage.setItem("trikedb-edge-style", edgeStyle); } catch (e) {}
  updateEdgeStyleButton();
};
updateEdgeStyleButton();
// ?theme=light|dark lets an embedding page pick the theme without touching
// the visitor's own saved preference.
const urlTheme = new URLSearchParams(location.search).get("theme");
if (urlTheme === "light" || urlTheme === "dark") {
  applyTheme(urlTheme, false);
} else {
  let savedTheme = null;
  try { savedTheme = localStorage.getItem("trikedb-theme"); } catch (e) {}
  applyTheme(savedTheme === "dark" ? "dark" : "light", false);
}

document.getElementById("btn-fit").onclick = () => network.fit({ animation: QUICK_CAMERA });
// full-text search: node ids + labels + node properties + edge attributes
// + free-text objects (attached to their subjects). Enter cycles matches.
const searchIndex = Object.create(null);
ids.forEach(id => {
  const parts = [id];
  const meta = NODES_META[id];
  if (meta) for (const v of Object.values(meta)) parts.push(String(v));
  searchIndex[id] = parts.join(" ").toLowerCase();
});
TRIPLES.forEach(t => {
  const extra = [];
  for (const [k, v] of Object.entries(t)) {
    if (k !== "s" && k !== "p" && k !== "o") extra.push(String(v));
  }
  if (/\\s/.test(t.o)) extra.push(t.o);   // 自由文オブジェクトは主語からも引けるように
  if (extra.length) {
    const blob = " " + extra.join(" ").toLowerCase();
    searchIndex[t.s] += blob;
    searchIndex[t.o] += blob;
  }
});
const searchBox = document.getElementById("search");
const searchCount = document.getElementById("search-count");
const querySearch = document.getElementById("query-search");
const searchToSparql = document.getElementById("btn-tosparql");
searchToSparql.disabled = !querySearch.value.trim();
querySearch.addEventListener("input", () => {
  searchToSparql.disabled = !querySearch.value.trim();
});
querySearch.addEventListener("keydown", event => {
  if (event.key === "Enter" && querySearch.value.trim()) searchToSparql.click();
});
let searchState = { q: "", hits: [], i: -1 };
searchBox.addEventListener("input", (e) => {
  const q = e.target.value.toLowerCase();
  searchState = { q, hits: q ? ids.filter(id => searchIndex[id].includes(q)) : [], i: -1 };
  searchCount.textContent = q ? `${searchState.hits.length}` : "";
});
// Advanced search has its own input beside the action. It does not depend on
// the separate node finder or on text hidden elsewhere in the interface.
searchToSparql.onclick = () => {
  const term = querySearch.value.trim().toLowerCase();
  if (!term) return;
  const q = JSON.stringify(term);
  document.getElementById("sparql-input").value =
    `SELECT ?s ?p ?o WHERE { ?s ?p ?o .\n  FILTER(CONTAINS(LCASE(STR(?s)), ${q})\n      || CONTAINS(LCASE(STR(?p)), ${q})\n      || CONTAINS(LCASE(STR(?o)), ${q})) }`;
  setSparqlOpen(true);
  document.getElementById("btn-run").click();
};
searchBox.addEventListener("keydown", (e) => {
  if (e.key !== "Enter" || !searchState.hits.length) {
    if (e.key === "Enter") searchCount.textContent = "0/0";
    return;
  }
  const n = searchState.hits.length;
  searchState.i = (searchState.i + (e.shiftKey ? -1 : 1) + n) % n;
  searchCount.textContent = `${searchState.i + 1}/${n}`;
  network.selectNodes(visualIds(searchState.hits));       // 全ヒットをハイライト
  const id = searchState.hits[searchState.i];  // 現在のヒットへズーム
  network.focus(nodeIds.get(id), { scale: 1.1, animation: QUICK_CAMERA });
  showDetail(id);
});

// A node keeps its id in the drawing — short, stable, and the thing you
// would paste into a query — and says what it is in words wherever there is
// room for words: the panel heading, every link to it, and the log. `name`
// first, then the two other spellings a graph already uses for the same
// thing. A node with none of them is its id, which for a record like
// PC-0007 is the honest answer rather than a missing one.
const HUMAN_KEYS = ["label", "name", "title", "summary"];
// Which property supplied the words, so the panel can show it as the
// heading without also listing it underneath as a property of itself.
const humanKeyOf = (id) => {
  const m = NODES_META[id] || {};
  return HUMAN_KEYS.find(k => m[k] !== undefined && m[k] !== null && String(m[k]).trim()) || "";
};
const nameOf = (id) => {
  const k = humanKeyOf(id);
  return k ? String(NODES_META[id][k]) : "";
};
// A link always carries the id in data-node (that is what gets focused) and
// keeps it in the tooltip when the visible text is the name instead.
function nodeLink(id) {
  const nm = nameOf(id);
  return nm ? `<a class="nodelink" data-node="${esc(id)}" title="${esc(id)}">${esc(nm)}</a>`
            : `<a class="nodelink" data-node="${esc(id)}">${esc(id)}</a>`;
}
const linkOrText = (x) => ids.includes(x) ? nodeLink(x) : linkify(x);

// --------------------------------------------------------- detail panel
// String({}) is "[object Object]", which is what an attribute holding a
// mapping used to render as. Nothing in the graph should hold one, but the
// file is hand-edited, and a stray `attrs: {}` key made every relation in
// the shipped demo read "attrs: [object Object]".
const predMeaning = p => RULES[p] && RULES[p].description
  ? `<span class="pred-meaning"> ${esc(RULES[p].description)}</span>` : "";

function relHTML(t, other, arrow) {
  const attrs = Object.entries(t).filter(([k]) => !["s", "p", "o"].includes(k));
  const cls = t.deprecated ? "rel deprecated" : "rel";
  return `<div class="${cls}">
    <span class="pred" data-pred="${esc(t.p)}" title="what ${esc(t.p)} declares" style="background:${PREDICATES[t.p]}">${esc(t.p)}</span>${predMeaning(t.p)}${arrow}
    ${linkOrText(other)}
    ${attrs.map(([k, v]) => `<div class="attr">${esc(k)}: ${linkify(v)}</div>`).join("")}
  </div>`;
}

// An event reads as when / what state it left this node in / what happened,
// with the rest of the action log (by, input, result) underneath — the point
// of attaching events to a node is being able to read its state off it.
function eventHTML(t, from) {
  const when = timeOf(t), st = stateOf(t);
  const skip = ["s", "p", "o", ...TIME_KEYS, ...STATE_KEYS];
  const attrs = Object.entries(t).filter(([k]) => !skip.includes(k) && k !== "note");
  const note = t.note === undefined ? "" : show(t.note);
  return `<div class="rel event">
    <div class="evhead">
      ${when ? `<span class="when">${esc(when)}</span>` : ""}
      ${st ? `<span class="state">${esc(st)}</span>` : ""}
      <span class="pred" data-pred="${esc(t.p)}" title="what ${esc(t.p)} declares" style="background:${PREDICATES[t.p]}">${esc(t.p)}</span>${predMeaning(t.p)}
    </div>
    <div class="evwhat">${from ? "&larr; " : ""}${linkOrText(from ? t.s : t.o)}</div>
    ${attrs.map(([k, v]) => `<div class="attr">${esc(k)}: ${linkify(v)}</div>`).join("")}
    ${note ? `<details class="event-note"><summary>note: ${esc(note.length > 48 ? note.slice(0, 48) + "…" : note)}</summary><div class="full-note">${linkify(note)}</div></details>` : ""}
  </div>`;
}

function nodeHTML(id) {
  const meta = NODES_META[id] || {};
  const own = eventsOf[id] || [], into = incomingOf[id] || [];
  const evs = own.concat(into).sort(byTime);
  const out = TRIPLES.filter(t => t.s === id && !isEventTriple(t));
  const inc = TRIPLES.filter(t => t.o === id && !isEventTriple(t));
  const nmKey = humanKeyOf(id), nm = nmKey ? String(meta[nmKey]) : "";
  let html = nm ? `<h2 class="human">${esc(nm)}</h2><div class="nodeid">${esc(id)}</div>`
                : `<h2>${esc(id)}</h2>`;
  if (meta.type) html += `<span class="pred" style="background:${NODE_TYPES[meta.type] || "#5a83b8"}">${esc(meta.type)}</span>`;
  const st = currentState(id);
  if (st) html += `<span class="state">${esc(st)}</span>`;
  // nmKey is already the heading; repeating it as a property says the
  // same sentence twice in the space of four lines.
  const props = Object.entries(meta).filter(([k]) => k !== "type" && k !== nmKey);
  if (props.length) html += "<h3>properties</h3>" + props.map(([k, v]) =>
    `<div class="rel"><div class="attr">${esc(k)}: ${linkify(v)}</div></div>`).join("");
  if (evs.length) html += `<h3>events &middot; ${evs.length}</h3>`
    + evs.map(t => eventHTML(t, t.o === id)).join("");
  if (out.length) html += "<h3>outgoing</h3>" + out.map(t => relHTML(t, t.o, "&rarr; ")).join("");
  if (inc.length) html += "<h3>incoming</h3>" + inc.map(t => relHTML(t, t.s, "&larr; ")).join("");
  return html;
}

// ------------------------------------------ the panel, and the way back
// Three things open in this one panel — a node, the whole log, a
// predicate's declaration — and each one replaces the view before it.
// That is the right shape, because each is the answer to a question the
// last view raised: the log names a node, a fact on that node names a
// predicate. What was missing is the way back out of an answer, so the
// panel now keeps the trail it took to get here and back walks one step
// of it. Closing clears the trail: reopening starts a new question
// rather than resuming an abandoned one.
const VIEWS = {
  node: { html: nodeHTML,  label: (id) => nameOf(id) || id },
  log:  { html: logHTML,   label: () => "action log" },
  rule: { html: rulesHTML, label: (p) => p || "predicates" },
};
const detail = document.getElementById("detail");
const btnBack = document.getElementById("btn-back");
let trail = [];

function openPanel(kind, arg) {
  const top = trail[trail.length - 1];
  // Opening the view you are already looking at is not a step, so it
  // must not become one you then have to press back through.
  if (!top || top.kind !== kind || top.arg !== arg) trail.push({ kind, arg });
  drawPanel();
}
function drawPanel() {
  const here = trail[trail.length - 1], prev = trail[trail.length - 2];
  document.getElementById("detail-body").innerHTML = VIEWS[here.kind].html(here.arg);
  if (prev) btnBack.innerHTML = "&larr; " + esc(VIEWS[prev.kind].label(prev.arg));
  document.body.classList.toggle("can-back", !!prev);
  detail.classList.add("open");
  document.body.classList.add("detail-open");
  detail.scrollTop = 0;
}
function closePanel() {
  trail = [];
  document.body.classList.remove("can-back");
  detail.classList.remove("open");
  document.body.classList.remove("detail-open");
}
btnBack.onclick = () => {
  trail.pop();
  if (!trail.length) { closePanel(); return; }
  drawPanel();
  // Stepping back to a node puts the drawing back where it was too.
  // The panel and the selection are two halves of one view, and
  // leaving the highlight on the node you just left says you are
  // somewhere you are not.
  const here = trail[trail.length - 1];
  if (here.kind === "node" && nodeIds.has(here.arg)) {
    network.selectNodes(visualIds([here.arg]));
    network.focus(nodeIds.get(here.arg), { scale: 1.1, animation: QUICK_CAMERA });
  }
};
document.getElementById("btn-close").onclick = closePanel;
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  const field = /^(INPUT|TEXTAREA|SELECT)$/.test((e.target.tagName || ""));
  if (field && !["focus-depth", "workflow-search", "workflow-tag-filter"].includes(e.target.id)) return;
  if (workflowPicker && !workflowPicker.hidden) {
    workflowPicker.hidden = true;
    workflowButton.setAttribute("aria-expanded", "false");
    return;
  }
  if (field) e.preventDefault();
  if (focusCenter !== null || workflowMode || queryHits !== null) clearFocus();
  if (detail.classList.contains("open")) closePanel();
});
const showDetail = (id) => openPanel("node", id);
document.getElementById("detail").addEventListener("click", (e) => {
  // The chip comes first: inside an event row it sits within the clickable
  // row itself, and asking what a predicate declares must not navigate away
  // from the fact that prompted the question.
  const chip = e.target.closest(".pred[data-pred]");
  if (chip) { showOntology(chip.dataset.pred); return; }
  const n = e.target.closest("a.nodelink") || e.target.closest(".rel.event[data-node]");
  if (n) focusNode(n.dataset.node);
});
// Clicking a line used to do nothing, which on a page where every line is
// a fact is a dead end. An edge answers for its subject — the node the
// relation hangs off, and for an event the node the event happened to, so
// the panel that opens has the rest of that node's history in it.
network.on("click", (params) => {
  if (params.nodes.length) {
    const id = ids[params.nodes[0]];
    if (!workflowMode) startFocus(id);
    showDetail(id); return;
  }
  if (params.edges.length) {
    const t = TRIPLES[params.edges[0]];
    if (t) {
      if (workflowMode) showDetail(t.s);
      else focusNode(t.s);
    }
    return;
  }
  if (focusCenter !== null || workflowMode || queryHits !== null) clearFocus();
});
function focusNode(id) {
  startFocus(id);
  network.selectNodes(visualIds([id]));
  network.focus(nodeIds.get(id), { scale: 1.1, animation: QUICK_CAMERA });
  showDetail(id);
}

// ------------------------------------------------------- the action log
// The events themselves live in the graph, on the line between the two
// objects, which is where they happened. Read across every node at once in
// time order they are also a log, and that is the one thing the drawing
// cannot show — so the same events run along the bottom as a strip and open
// in full in the panel. Neither is the events' home; both are readings of it.
const timeline = eventTriples.slice().sort(byTime);
const btnEvents = document.getElementById("btn-events");
if (!timeline.length) btnEvents.style.display = "none";
else btnEvents.textContent = (uiJa ? "変更履歴" : "events") + " \\u00b7 " + timeline.length;
function timelineHTML(t) {
  const when = timeOf(t), st = stateOf(t);
  return `<div class="rel event" data-node="${esc(t.s)}">
    <div class="evhead">
      ${when ? `<span class="when">${esc(when)}</span>` : ""}
      ${st ? `<span class="state">${esc(st)}</span>` : ""}
      <span class="pred" data-pred="${esc(t.p)}" title="what ${esc(t.p)} declares" style="background:${PREDICATES[t.p]}">${esc(t.p)}</span>
      ${nodeLink(t.s)}
    </div>
    <div class="evwhat">&rarr; ${ids.includes(t.o) ? nodeLink(t.o)
      : esc(t.o.length > 90 ? t.o.slice(0, 90) + "\\u2026" : t.o)}</div>
  </div>`;
}
// The strip. Newest first, same order as the panel log and as history():
// a log you append to reads from the top.
const rail = document.getElementById("striprail");
function tickHTML(t, i) {
  const when = timeOf(t), st = stateOf(t);
  return `<div class="tick" data-ev="${i}" data-node="${esc(t.s)}" title="${esc(t.s + " " + t.p + " " + t.o)}">
    <div class="tickhead">
      ${when ? `<span class="when">${esc(when)}</span>` : ""}
      ${st ? `<span class="state">${esc(st)}</span>` : ""}
    </div>
    <div class="ticknode">
      <span class="pred" style="background:${PREDICATES[t.p]}">${esc(t.p)}</span>
      <span class="tickname">${esc(nameOf(t.s) || t.s)}</span>
    </div>
  </div>`;
}
if (timeline.length) {
  document.getElementById("stripcount").textContent = timeline.length
    + (uiJa ? " 件" : " events");
  rail.innerHTML = timeline.map(tickHTML).join("");
  document.body.classList.add("strip-on");
  btnEvents.classList.add("active");
  btnEvents.setAttribute("aria-pressed", "true");
}
rail.addEventListener("click", (e) => {
  const el = e.target.closest(".tick");
  if (!el) return;
  rail.querySelectorAll(".tick.on").forEach(n => n.classList.remove("on"));
  el.classList.add("on");
  focusNode(el.dataset.node);
});
btnEvents.onclick = () => {
  const on = document.body.classList.toggle("strip-on");
  btnEvents.classList.toggle("active", on);
  btnEvents.setAttribute("aria-pressed", String(on));
};
document.getElementById("btn-fulllog").onclick = () => showTimeline();

function logHTML() {
  return `<h2>${uiJa ? "変更履歴" : "action log"}</h2><h3>${timeline.length} ${uiJa ? "件 · 新しい順" : `event${timeline.length === 1 ? "" : "s"} · newest first`}</h3>`
    + timeline.map(timelineHTML).join("");
}
function showTimeline() { openPanel("log", ""); }

// ------------------------------------------------------ the declarations
// Every line on this page was allowed in by a rule, and the rules were the
// one thing the page never showed. You could read that a courier delivered
// an order and not that DELIVERED_TO refuses to be written at all until
// SHIPPED_FROM has happened, or that only a courier may write it. A
// declaration is part of the graph, so it gets drawn with it: the button
// lists every predicate, and a predicate chip anywhere in the panel opens
// its own declaration next to the fact that raised the question.
const ruleNames = Object.keys(RULES);
const enforced = ruleNames.filter(p => RULE_ORDER.some(k => (RULES[p][k] || []).length));
function ruleHTML(p) {
  const r = RULES[p] || {};
  // domain, range and by name alternatives; requires names steps that
  // must ALL hold. Running either kind together on one line with a
  // separator hides which of the two a reader is looking at.
  const rows = RULE_ORDER.filter(k => (r[k] || []).length).map(k => {
    const vals = r[k].map(v => `<code>${esc(v)}</code>`);
    const head = `<span class="rulekey">${k}</span>${esc(RULE_SAYS[k])}`;
    if (vals.length === 1) return `<div class="attr">${head}: ${vals[0]}</div>`;
    if (k !== "requires") return `<div class="attr">${head} one of: ${vals.join(" &middot; ")}</div>`;
    return `<div class="attr"><span class="rulekey">requires</span>all of these must have happened first:</div>`
      + vals.map(v => `<div class="attr rulemore">${v}</div>`).join("");
  }).join("");
  return `<div class="rel rule">
    <span class="pred" style="background:${PREDICATES[p] || "#5a83b8"}">${esc(p)}</span>
    ${r.n ? `<span class="when">${r.n} ${uiJa ? "トリプル" : `triple${r.n === 1 ? "" : "s"}`}</span>` : ""}
    ${r.description_ja ? `<div class="attr">${esc(r.description_ja)}</div>` : ""}
    ${r.description ? `<div class="attr">${esc(r.description)}</div>` : ""}
    ${rows || `<div class="undeclared">${uiJa ? "追加の制約は宣言されていません" : "nothing declared \\u2014 anything may write this"}</div>`}
  </div>`;
}
function rulesHTML(only) {
  const names = only && RULES[only] ? [only] : ruleNames;
  const head = only && RULES[only]
    ? `<h2>${esc(only)}</h2><h3>${uiJa ? "この関係の説明と制約" : "what this predicate declares"}</h3>`
    : uiJa
      ? `<h2>関係の説明・ルール</h2><h3>${ruleNames.length}種類 · 制約あり ${enforced.length}種類</h3>`
      : `<h2>predicates</h2><h3>${ruleNames.length} predicate type${ruleNames.length === 1 ? "" : "s"}`
        + ` &middot; ${enforced.length} enforced</h3>`;
  return head + names.map(ruleHTML).join("");
}
function showOntology(only) { openPanel("rule", (only && RULES[only]) ? only : ""); }
const btnOnto = document.getElementById("btn-onto");
if (!ruleNames.length) btnOnto.style.display = "none";
else {
  btnOnto.textContent = (uiJa ? "関係の説明・ルールを見る" : "View relation definitions")
    + " \\u00b7 " + ruleNames.length;
  btnOnto.onclick = () => showOntology();
}

// ------------------------------------------------------- SPARQL console
const sparqlPanel = document.getElementById("sparql");
const syncSparqlHeight = () => document.documentElement.style.setProperty(
  "--sparql-height", sparqlPanel.classList.contains("open") ? sparqlPanel.offsetHeight + "px" : "0px");
new ResizeObserver(syncSparqlHeight).observe(sparqlPanel);
function setSparqlOpen(open) {
  const button = document.getElementById("btn-sparql");
  sparqlPanel.classList.toggle("open", open);
  document.body.classList.toggle("sparql-open", open);
  syncSparqlHeight();
  button.classList.toggle("active", open);
  button.setAttribute("aria-expanded", String(open));
  button.textContent = uiJa
    ? (open ? "SPARQLクエリを閉じる" : "SPARQLクエリを開く")
    : (open ? "Close SPARQL query" : "Open SPARQL query");
}
document.getElementById("btn-sparql").onclick = () =>
  setSparqlOpen(!document.getElementById("sparql").classList.contains("open"));
let store = null;
async function ensureStore() {
  if (store) return store;
  const mod = await import("https://cdn.jsdelivr.net/npm/oxigraph@0.4.11/web.js");
  await mod.default();
  store = new mod.Store();
  try { store.load(NT, { format: "application/n-triples" }); }
  catch (e) { store.load(NT, "application/n-triples"); }
  return store;
}
const shorten = (v) => v && v.startsWith && v.startsWith(BASE)
  ? decodeURIComponent(v.slice(BASE.length)) : v;
document.getElementById("btn-run").onclick = async () => {
  const box = document.getElementById("results");
  box.innerHTML = '<span class="hint">loading engine\\u2026</span>';
  try {
    const s = await ensureStore();
    const result = s.query("PREFIX t: <" + BASE + ">\\nPREFIX pplan: <http://purl.org/net/p-plan#>\\nPREFIX prov: <http://www.w3.org/ns/prov#>\\nPREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>\\n" + document.getElementById("sparql-input").value);
    if (typeof result === "boolean") {
      if (queryHits !== null) clearFocus();
      box.innerHTML = `<table><tr><th>ASK</th></tr><tr><td>${result ? "yes" : "no"}</td></tr></table>`;
      return;
    }
    const rows = [];
    for (const binding of result) {
      const row = Object.create(null);
      for (const [k, term] of binding) row[k] = shorten(term.value);
      rows.push(row);
    }
    if (!rows.length) {
      if (queryHits !== null) clearFocus();
      box.innerHTML = '<span class="hint">no matches</span>';
      return;
    }
    const cols = Object.keys(rows[0]);
    box.innerHTML = `<table><tr>${cols.map(c => `<th>?${esc(c)}</th>`).join("")}</tr>` +
      rows.map(r => `<tr>${cols.map(c => `<td>${esc(r[c] ?? "")}</td>`).join("")}</tr>`).join("") +
      "</table>";
    const allowed = new Set(visibleNodes());
    const hits = [...new Set(rows.flatMap(r => Object.values(r)))].filter(v => allowed.has(v));
    if (hits.length) {
      if (workflowMode) clearFocus();
      focusCenter = null; focusNodes = null;
      queryHits = new Set(hits);
      updateFocus();
      refreshVisibility(true, false);
      network.selectNodes(visualIds(hits));
      requestAnimationFrame(() => {
        syncSparqlHeight();
        network.fit({ nodes: visualIds([...queryNodes]), animation: QUICK_CAMERA });
      });
    } else {
      if (queryHits !== null) clearFocus();
      box.insertAdjacentHTML("beforeend", '<div class="hint">No graph nodes in these results.</div>');
    }
  } catch (err) {
    box.innerHTML = `<div class="err">${esc(err.message || err)}</div>`;
  }
};
// Keep graph selection, filters, camera, and open panels while switching UI
// language. The URL records the choice so a shared link opens the same UI.
document.getElementById("btn-language").onclick = () => {
  uiJa = !uiJa;
  const url = new URL(location.href);
  url.searchParams.set("lang", uiJa ? "ja" : "en");
  history.replaceState(history.state, "", url);
  applyStaticLanguage();
  updateFilterControlsLanguage();
  updateThemeButton();
  updateShapeButton();
  updateEdgeStyleButton();
  updateFocus();
  if (!workflowPicker.hidden) renderWorkflowPicker();
  if (timeline.length) {
    btnEvents.textContent = (uiJa ? "変更履歴" : "events") + " \\u00b7 " + timeline.length;
    document.getElementById("stripcount").textContent = timeline.length
      + (uiJa ? " 件" : " events");
  }
  if (ruleNames.length) btnOnto.textContent =
    (uiJa ? "関係の説明・ルールを見る" : "View relation definitions") + " \\u00b7 " + ruleNames.length;
  setSparqlOpen(sparqlPanel.classList.contains("open"));
  if (trail.length) drawPanel();
};
function updateFilterControlsLanguage() {
  const labels = {
    "type-select-all": ["すべて", "all", "すべてのノード種別を表示", "show all node types"],
    "type-select-none": ["なし", "none", "すべてのノード種別を非表示", "hide all node types"],
    "workspace-select-all": ["すべて", "all", "すべてのグラフを表示", "show all member graphs"],
    "workspace-select-none": ["なし", "none", "すべてのグラフを非表示", "hide all member graphs"],
    "workspace-filter-label": ["ワークスペース:", "workspace:",
      "この画面は複数のグラフをまとめたものです。クリックで表示を切り替えます。",
      "this view is a workspace: a read-only union of member graphs — click a chip to show/hide one"],
  };
  for (const [id, values] of Object.entries(labels)) {
    const el = document.getElementById(id);
    if (!el) continue;
    el.textContent = values[uiJa ? 0 : 1];
    el.title = values[uiJa ? 2 : 3];
  }
}
updateFilterControlsLanguage();
</script>
<!-- trikedb:hash:__CONTENT_HASH__ -->
</body>
</html>
"""


def to_html(
    db,
    path: Union[str, Path, None] = None,
    title: str = "trikedb knowledge graph",
    event_predicates=None,
    layout: str = "auto",
    workflow_predicates=None,
    workflow_membership_predicate: str | None = None,
    offline: bool = False,
) -> str:
    """Render the graph to a single-file interactive HTML workbench (CDN dependencies).

    The header shows the embedded TrikeDB logo and the customizable ``title``.

    event_predicates: which predicates carry change events. An event is
    attached to its subject — the node whose state it changed — which
    gets the event's latest `state:` on its label and the full history
    in the detail panel. The event itself is drawn where it happened:
    on the line between the two objects, in the action colour, labelled
    with its date and the state it left behind. The `events` button in
    the header reads the same log across every node in time order.
    None detects them: a predicate is an event predicate when its triples
    carry a time attribute (`at:`, `when:`, `date:`, ...) or their object
    opens with a date. Pass an explicit list (or []) to override it.

    layout: initial layout — "flow" (hierarchical left-to-right, best
    for pipeline-shaped graphs), "free" (force-directed, best for dense
    hub-shaped graphs), or "auto" (flow for declared workflow graphs up to
    150 triples; free for general graphs and larger graphs).
    A toggle button switches at runtime either way.

    workflow_predicates: predicate name(s) whose directed edges define
    workflow order. ``workflow_membership_predicate`` identifies edges from
    a workflow definition node to its steps (for example, ``HAS_STEP``).
    Both are explicit because TrikeDB does not assign business meaning to a
    vocabulary by default. Workflow selection uses membership; only order
    predicates position and connect steps.

    offline: embed pinned vis-network and Oxigraph JS/WASM assets in the page,
    so graph rendering and SPARQL work without network access after export.
    """
    predicates = db.predicates()
    colors = {p: PALETTE[i % len(PALETTE)] for i, p in enumerate(predicates)}
    triples = [t.to_dict() for t in db]
    nodes_meta = dict(getattr(db, "nodes_meta", {}))
    types = sorted({p["type"] for p in nodes_meta.values() if p.get("type")})
    reversed_palette = PALETTE[::-1]
    type_colors = {t: reversed_palette[i % len(reversed_palette)] for i, t in enumerate(types)}
    nt = db.to_rdflib().serialize(format="nt")

    if event_predicates is None:
        event_preds = sorted({t.p for t in db if _is_event(t)})
    else:
        event_preds = sorted({str(p) for p in event_predicates})

    if workflow_predicates is None:
        # The dedicated YAML shorthand compiles to this canonical vocabulary.
        # Its semantic node type is enough to opt in; callers with a custom
        # graph vocabulary can still pass explicit predicates below.
        has_workflow_nodes = any(
            meta.get("type") == "workflow" for meta in nodes_meta.values()
        )
        has_standard_membership = any(t.p == "HAS_STEP" for t in db)
        workflow_preds = ["NEXT_STEP"] if has_workflow_nodes and has_standard_membership else []
        if workflow_preds and workflow_membership_predicate is None:
            workflow_membership_predicate = "HAS_STEP"
    elif isinstance(workflow_predicates, str):
        workflow_preds = [workflow_predicates]
    else:
        workflow_preds = [str(p) for p in workflow_predicates]
    workflow_preds = sorted(set(workflow_preds))
    if workflow_preds and workflow_membership_predicate:
        _validate_workflows(triples, set(workflow_preds), workflow_membership_predicate)

    # Which objects of an event triple are payloads rather than nodes in
    # their own right. A name the graph says anything else about — node
    # properties, or an outgoing edge — is an entity, and stays one.
    entity_ids = {t.s for t in db} | set(nodes_meta)
    event_nodes = sorted({t.o for t in db if t.p in set(event_preds)} - entity_ids)

    # What each predicate declares about itself, alongside how often it is
    # actually used. A predicate the ontology never mentions still belongs
    # in this list: "nothing declared" is the fact a reader most needs, and
    # leaving it out would make the page look stricter than the graph is.
    declared = dict(getattr(db, "ontology", {}) or {})
    predicate_rules = dict(getattr(db, "predicate_rules", {}) or {})
    predicate_descriptions_ja = dict(getattr(db, "predicate_descriptions_ja", {}) or {})
    counts: dict = {}
    for t in db:
        counts[t.p] = counts.get(t.p, 0) + 1
    rules_data = {}
    for name in sorted(set(predicates) | set(declared)):
        entry: dict = {}
        desc = declared.get(name) or ""
        if desc:
            entry["description"] = desc
        if predicate_descriptions_ja.get(name):
            entry["description_ja"] = predicate_descriptions_ja[name]
        for key, want in (predicate_rules.get(name) or {}).items():
            entry[key] = list(want)
        if counts.get(name):
            entry["n"] = counts[name]
        rules_data[name] = entry

    graph_names = sorted({t.attrs.get("graph") for t in db if t.attrs.get("graph")})
    graph_colors = {g: PALETTE[(i + 3) % len(PALETTE)] for i, g in enumerate(graph_names)}

    if layout == "auto":
        # Hierarchical layout is useful when edges encode an actual ordered
        # workflow. Applying it to an ordinary knowledge graph invents a
        # left-to-right process from unrelated business relations and packs
        # node and edge labels together (notably in the quickstart graph).
        flow_default = (
            len(triples) <= 150
            and not graph_names
            and bool(workflow_preds)
        )
    else:
        flow_default = layout == "flow"

    n_nodes = len(db.nodes())
    workspace = getattr(db, "workspace", None)
    graph_summary = f"{len(workspace)} workspace graphs" if workspace is not None else "one YAML file"
    subtitle = f"{len(triples)} triples &middot; {n_nodes} nodes &middot; {graph_summary}"
    brand_logo = base64.b64encode(
        files("trikedb").joinpath("trikedb-horizontal.png").read_bytes()
    ).decode("ascii")

    def json_safe(value):
        # YAML permits nonfinite numbers; JSON.parse does not. Display their
        # spelling as text instead of letting one property break the page.
        import datetime
        import math
        if isinstance(value, float) and not math.isfinite(value):
            return str(value)
        # YAML also parses an unquoted 2025-04-01 into a date, and json
        # cannot serialise one — which is to say the most natural way to
        # write `at:` used to raise TypeError instead of rendering a page.
        if isinstance(value, (datetime.datetime, datetime.date, datetime.time)):
            return value.isoformat()
        if isinstance(value, dict):
            return {k: json_safe(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [json_safe(v) for v in value]
        return value

    def script_json(value):
        # JSON.parse avoids JavaScript object-literal __proto__ semantics.
        encoded = json.dumps(json.dumps(json_safe(value), ensure_ascii=False,
                                        allow_nan=False), ensure_ascii=False)
        encoded = (encoded.replace("<", "\\u003c").replace(">", "\\u003e")
                   .replace("&", "\\u0026").replace("\u2028", "\\u2028")
                   .replace("\u2029", "\\u2029"))
        return f"JSON.parse({encoded})"

    replacements = {
        "TITLE": escape(str(title), quote=True), "SUBTITLE": subtitle,
        "VERSION": escape(__version__, quote=True),
        "BRAND_LOGO": brand_logo,
        "TRIPLES": script_json(triples), "PREDICATES": script_json(colors),
        "NODES_META": script_json(nodes_meta), "NODE_TYPES": script_json(type_colors),
        "NT": script_json(nt), "EVENT_PREDICATES": script_json(event_preds),
        "EVENT_NODES": script_json(event_nodes),
        "RULES": script_json(rules_data),
        "GRAPHS": script_json(graph_colors),
        "LEVELS": script_json(_levels(triples, nodes_meta)),
        "WORKFLOW_PREDICATES": script_json(workflow_preds),
        "WORKFLOW_MEMBERSHIP_PREDICATE": script_json(workflow_membership_predicate),
        "FLOW_DEFAULT": "true" if flow_default else "false",
        "CONTENT_HASH": db.content_hash(),
    }
    # Replacement values are data, and must never be expanded as templates.
    html = re.sub(r"__([A-Z_]+)__", lambda m: replacements[m[1]], _TEMPLATE)
    if offline:
        html = _embed_offline_assets(html)
    if path is not None:
        from . import storage
        # Through the storage layer, so -o s3://bucket/kg/graph.html
        # publishes the workbench instead of failing on a local path that
        # was never going to exist.
        storage.write_text(path, html)
    return html


def _embed_offline_assets(html: str) -> str:
    """Replace the two CDN dependencies with packaged, pinned browser assets."""
    assets = files("trikedb").joinpath("assets")
    vis = assets.joinpath("vis-network-9.1.9.min.js").read_text(encoding="utf-8")
    module = assets.joinpath("oxigraph-0.4.11-web.js").read_bytes()
    wasm = assets.joinpath("oxigraph-0.4.11-web_bg.wasm").read_bytes()
    notices = "\n".join(
        assets.joinpath(name).read_text(encoding="utf-8")
        for name in ("vis-network-LICENSE-MIT.txt", "oxigraph-LICENSE-MIT.txt")
    )
    # A literal closing script tag inside a vendor bundle would terminate the
    # inline script in HTML. Escape it even if the pinned bundle lacks one.
    vis = re.sub(r"</script", r"<\\/script", vis, flags=re.IGNORECASE)
    cdn_vis = '<script src="https://unpkg.com/vis-network@9.1.9/standalone/umd/vis-network.min.js"></script>'
    assert cdn_vis in html
    html = html.replace(cdn_vis, f"<script>\n{vis}\n</script>", 1)
    cdn_oxigraph = 'const mod = await import("https://cdn.jsdelivr.net/npm/oxigraph@0.4.11/web.js");\n  await mod.default();'
    assert cdn_oxigraph in html
    # Blob module import works on file:// pages. Pass the bundled WASM bytes
    # explicitly, avoiding Oxigraph's default fetch(new URL(..., import.meta.url)).
    loader = (
        'const source = Uint8Array.from(atob(document.getElementById("trikedb-oxigraph-module").textContent), c => c.charCodeAt(0));\n'
        '  const url = URL.createObjectURL(new Blob([source], {type: "text/javascript"}));\n'
        '  let mod;\n'
        '  try { mod = await import(url); } finally { URL.revokeObjectURL(url); }\n'
        '  const wasm = Uint8Array.from(atob(document.getElementById("trikedb-oxigraph-wasm").textContent), c => c.charCodeAt(0));\n'
        '  await mod.default(wasm);'
    )
    html = html.replace(cdn_oxigraph, loader, 1)
    payload = (
        '<script type="text/plain" id="trikedb-oxigraph-module">'
        + base64.b64encode(module).decode("ascii") + '</script>\n'
        '<script type="text/plain" id="trikedb-oxigraph-wasm">'
        + base64.b64encode(wasm).decode("ascii") + '</script>\n'
        '<!-- Bundled third-party assets: vis-network 9.1.9 and Oxigraph 0.4.11.\n'
        + notices.replace("--", "- -") + '\n-->'
    )
    return html.replace("</body>", payload + "\n</body>", 1)
