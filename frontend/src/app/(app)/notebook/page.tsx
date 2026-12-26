"use client";

import React, { useEffect, useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { FolderPlus, Plus, Search, Save, Trash2, Pin, FileText } from "lucide-react";
import { apiFetch, buildQuery } from "@/lib/api";
import { useAppStore } from "@/lib/store";
import { Badge, Button, Card, Input, Label, Select, Textarea } from "@/components/ui/primitives";
import { cn, formatDate } from "@/lib/utils";

export default function NotebookPage() {
  const qc = useQueryClient();
  const toast = useAppStore((s) => s.toast);
  const [folderId, setFolderId] = useState("");
  const [search, setSearch] = useState("");
  const [newFolder, setNewFolder] = useState("");
  const [activeId, setActiveId] = useState<string | null>(null);
  const [preview, setPreview] = useState(false);

  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const [entryType, setEntryType] = useState("note");
  const [noteFolderId, setNoteFolderId] = useState("");
  const [isPinned, setIsPinned] = useState(false);

  const { data: folders = [] } = useQuery({
    queryKey: ["notebook-folders"],
    queryFn: () => apiFetch("/api/v1/notebook/folders"),
  });

  const qs = buildQuery({ folder_id: folderId, search });
  const { data: notes = [] } = useQuery({
    queryKey: ["notebook-notes", qs],
    queryFn: () => apiFetch(`/api/v1/notebook/notes${qs}`),
  });

  const activeNote = notes.find((n: any) => n.id === activeId);

  useEffect(() => {
    if (!activeId && notes.length > 0) setActiveId(notes[0].id);
  }, [notes, activeId]);

  useEffect(() => {
    if (activeNote) {
      setTitle(activeNote.title);
      setContent(activeNote.content || "");
      setEntryType(activeNote.entry_type || "note");
      setNoteFolderId(activeNote.folder_id || "");
      setIsPinned(!!activeNote.is_pinned);
    }
  }, [activeNote]);

  const addFolderMut = useMutation({
    mutationFn: (name: string) =>
      apiFetch("/api/v1/notebook/folders", { method: "POST", body: JSON.stringify({ name }) }),
    onSuccess: () => {
      setNewFolder("");
      qc.invalidateQueries({ queryKey: ["notebook-folders"] });
    },
  });

  const createNoteMut = useMutation({
    mutationFn: () =>
      apiFetch("/api/v1/notebook/notes", {
        method: "POST",
        body: JSON.stringify({ title: "New Trading Note", content: "## Notes\n- ", folder_id: folderId || null }),
      }),
    onSuccess: (n: any) => {
      qc.invalidateQueries({ queryKey: ["notebook-notes"] });
      setActiveId(n.id);
    },
  });

  const saveNoteMut = useMutation({
    mutationFn: () =>
      apiFetch(`/api/v1/notebook/notes/${activeId}`, {
        method: "PATCH",
        body: JSON.stringify({ title, content, entry_type: entryType, folder_id: noteFolderId || null, is_pinned: isPinned }),
      }),
    onSuccess: () => {
      toast({ title: "Note saved" });
      qc.invalidateQueries({ queryKey: ["notebook-notes"] });
    },
  });

  const deleteNoteMut = useMutation({
    mutationFn: (id: string) => apiFetch(`/api/v1/notebook/notes/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      setActiveId(null);
      qc.invalidateQueries({ queryKey: ["notebook-notes"] });
    },
  });

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold tracking-tight">Notebook</h1>
          <p className="text-xs text-muted">Rich markdown workspace with folders, checklists, tables, and linked reviews.</p>
        </div>
        <Button size="sm" onClick={() => createNoteMut.mutate()}>
          <Plus className="h-3.5 w-3.5" /> New Note
        </Button>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 min-h-[600px]">
        {/* Folders */}
        <Card className="lg:col-span-2 p-3 space-y-3">
          <div className="text-[11px] font-semibold text-muted uppercase">Folders</div>
          <div className="space-y-1 text-xs">
            <button
              onClick={() => setFolderId("")}
              className={cn("w-full text-left px-2 py-1.5 rounded-lg", folderId === "" ? "bg-accent/15 text-accent font-medium" : "text-muted hover:bg-elevated")}
            >
              All Notes
            </button>
            {folders.map((f: any) => (
              <button
                key={f.id}
                onClick={() => setFolderId(f.id)}
                className={cn("w-full text-left px-2 py-1.5 rounded-lg flex items-center gap-2", folderId === f.id ? "bg-accent/15 text-accent font-medium" : "text-muted hover:bg-elevated")}
              >
                <span className="h-2 w-2 rounded-full" style={{ background: f.color }} />
                <span className="truncate">{f.name}</span>
              </button>
            ))}
          </div>
          <div className="flex gap-1 pt-2 border-t border-border">
            <Input placeholder="New folder" value={newFolder} onChange={(e) => setNewFolder(e.target.value)} className="h-7 text-xs" />
            <Button size="icon" variant="outline" className="h-7 w-7 shrink-0" onClick={() => newFolder.trim() && addFolderMut.mutate(newFolder.trim())}>
              <FolderPlus className="h-3.5 w-3.5" />
            </Button>
          </div>
        </Card>

        {/* Note list */}
        <Card className="lg:col-span-3 p-3 space-y-2.5">
          <div className="relative">
            <Search className="h-3.5 w-3.5 absolute left-2.5 top-2.5 text-muted" />
            <Input placeholder="Search notes…" value={search} onChange={(e) => setSearch(e.target.value)} className="pl-8 h-8 text-xs" />
          </div>
          <div className="space-y-1.5 max-h-[520px] overflow-y-auto">
            {notes.length === 0 ? (
              <p className="text-xs text-muted text-center py-8">No notes found.</p>
            ) : (
              notes.map((n: any) => (
                <button
                  key={n.id}
                  onClick={() => setActiveId(n.id)}
                  className={cn(
                    "w-full text-left rounded-lg border p-2.5 transition-colors",
                    activeId === n.id ? "border-accent bg-accent/10" : "border-border hover:bg-elevated/50"
                  )}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-semibold truncate">{n.title}</span>
                    {n.is_pinned && <Pin className="h-3 w-3 text-accent shrink-0" />}
                  </div>
                  <div className="flex items-center justify-between mt-1 text-[10px] text-muted">
                    <Badge variant="outline" className="text-[9px] px-1.5">{n.entry_type}</Badge>
                    <span>{formatDate(n.updated_at)}</span>
                  </div>
                </button>
              ))
            )}
          </div>
        </Card>

        {/* Editor */}
        <Card className="lg:col-span-7 flex flex-col">
          {!activeNote ? (
            <div className="flex-1 flex flex-col items-center justify-center text-muted text-xs p-8">
              <FileText className="h-8 w-8 mb-2 opacity-40" />
              Select a note or click “New Note”.
            </div>
          ) : (
            <div className="p-4 flex flex-col flex-1 gap-3">
              <div className="flex items-center gap-2 flex-wrap">
                <Input value={title} onChange={(e) => setTitle(e.target.value)} className="flex-1 font-semibold" />
                <Button variant={isPinned ? "primary" : "outline"} size="icon" onClick={() => setIsPinned((p) => !p)} title="Pin note">
                  <Pin className="h-3.5 w-3.5" />
                </Button>
                <Button variant="outline" size="sm" onClick={() => setPreview((p) => !p)}>
                  {preview ? "Edit" : "Preview"}
                </Button>
                <Button size="sm" onClick={() => saveNoteMut.mutate()}>
                  <Save className="h-3.5 w-3.5" /> Save
                </Button>
                <Button variant="danger" size="icon" onClick={() => deleteNoteMut.mutate(activeNote.id)}>
                  <Trash2 className="h-3.5 w-3.5" />
                </Button>
              </div>
              <div className="grid grid-cols-2 gap-2 text-xs">
                <div>
                  <Label>Category</Label>
                  <Select value={entryType} onChange={(e) => setEntryType(e.target.value)} className="h-8 text-xs">
                    <option value="note">General Note</option>
                    <option value="daily">Daily Note</option>
                    <option value="pre_market">Pre-Market Plan</option>
                    <option value="weekly">Weekly Review</option>
                    <option value="monthly">Monthly Review</option>
                    <option value="backtest">Backtesting Note</option>
                    <option value="replay">Replay Note</option>
                  </Select>
                </div>
                <div>
                  <Label>Folder</Label>
                  <Select value={noteFolderId} onChange={(e) => setNoteFolderId(e.target.value)} className="h-8 text-xs">
                    <option value="">Unfiled</option>
                    {folders.map((f: any) => <option key={f.id} value={f.id}>{f.name}</option>)}
                  </Select>
                </div>
              </div>
              {preview ? (
                <div className="flex-1 rounded-lg border border-border bg-canvas p-4 text-xs prose-edge overflow-y-auto min-h-[360px]">
                  <ReactMarkdown remarkPlugins={[remarkGfm]}>{content || "*Empty note*"}</ReactMarkdown>
                </div>
              ) : (
                <Textarea
                  value={content}
                  onChange={(e) => setContent(e.target.value)}
                  className="flex-1 font-mono text-xs min-h-[360px]"
                  placeholder="Write using Markdown — supports tables, checklists (- [ ]), headings, bold, and lists."
                />
              )}
            </div>
          )}
        </Card>
      </div>
    </div>
  );
}
