"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  FolderPlus,
  Plus,
  Search,
  Save,
  Trash2,
  Pin,
  Star,
  Copy,
  FileText,
  Tag,
  Link2,
  X,
} from "lucide-react";
import { apiFetch, buildQuery } from "@/lib/api";
import { useAppStore } from "@/lib/store";
import { Badge, Button, Card, Input, Label, Select, Textarea } from "@/components/ui/primitives";
import { cn, formatDate } from "@/lib/utils";

export default function NotebookPage() {
  const qc = useQueryClient();
  const toast = useAppStore((s) => s.toast);
  const [folderId, setFolderId] = useState("");
  const [search, setSearch] = useState("");
  const [tagFilter, setTagFilter] = useState("");
  const [favoritesOnly, setFavoritesOnly] = useState(false);
  const [newFolder, setNewFolder] = useState("");
  const [newFolderParent, setNewFolderParent] = useState("");
  const [activeId, setActiveId] = useState<string | null>(null);
  const [preview, setPreview] = useState(false);

  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const [entryType, setEntryType] = useState("note");
  const [noteFolderId, setNoteFolderId] = useState("");
  const [tradeId, setTradeId] = useState("");
  const [tags, setTags] = useState<string[]>([]);
  const [tagInput, setTagInput] = useState("");
  const [isPinned, setIsPinned] = useState(false);
  const [isFavorite, setIsFavorite] = useState(false);
  const [saveState, setSaveState] = useState<"idle" | "saving" | "saved">("idle");
  const dirtyRef = useRef(false);
  const lastHydratedIdRef = useRef<string | null>(null);

  const { data: folders = [] } = useQuery({
    queryKey: ["notebook-folders"],
    queryFn: () => apiFetch("/api/v1/notebook/folders"),
  });

  const { data: templates = [] } = useQuery({
    queryKey: ["versioned-templates"],
    queryFn: () => apiFetch("/api/v1/routines/templates"),
  });

  const qs = buildQuery({
    folder_id: folderId,
    search,
    tag: tagFilter,
    favorites_only: favoritesOnly ? "true" : "",
  });
  const { data: notes = [] } = useQuery({
    queryKey: ["notebook-notes", qs],
    queryFn: () => apiFetch(`/api/v1/notebook/notes${qs}`),
  });

  const activeNote = notes.find((n: any) => n.id === activeId);

  // Build ordered nested folder tree list for sidebar & selects
  const nestedFolders = useMemo(() => {
    const byParent = new Map<string, any[]>();
    for (const f of folders) {
      const p = f.parent_id || "";
      if (!byParent.has(p)) byParent.set(p, []);
      byParent.get(p)!.push(f);
    }
    const out: { folder: any; depth: number }[] = [];
    const seen = new Set<string>();
    const walk = (parentId: string, depth: number) => {
      for (const f of byParent.get(parentId) || []) {
        if (seen.has(f.id)) continue;
        seen.add(f.id);
        out.push({ folder: f, depth: Math.min(depth, 3) });
        walk(f.id, depth + 1);
      }
    };
    walk("", 0);
    // Append any orphans
    for (const f of folders) {
      if (!seen.has(f.id)) out.push({ folder: f, depth: 0 });
    }
    return out;
  }, [folders]);

  useEffect(() => {
    if (!activeId && notes.length > 0) setActiveId(notes[0].id);
  }, [notes, activeId]);

  useEffect(() => {
    if (!activeNote) {
      if (!activeId) lastHydratedIdRef.current = null;
      return;
    }
    // Only hydrate local editor fields when switching notes, never mid-edit on background refetch
    if (lastHydratedIdRef.current === activeNote.id) return;
    lastHydratedIdRef.current = activeNote.id;
    dirtyRef.current = false;
    setTitle(activeNote.title);
    setContent(activeNote.content || "");
    setEntryType(activeNote.entry_type || "note");
    setNoteFolderId(activeNote.folder_id || "");
    setTradeId(activeNote.trade_id || "");
    setTags(activeNote.tags_json || []);
    setIsPinned(!!activeNote.is_pinned);
    setIsFavorite(!!activeNote.is_favorite);
    setSaveState("idle");
  }, [activeNote, activeId]);

  const addFolderMut = useMutation({
    mutationFn: () =>
      apiFetch("/api/v1/notebook/folders", {
        method: "POST",
        body: JSON.stringify({ name: newFolder.trim(), parent_id: newFolderParent || null }),
      }),
    onSuccess: () => {
      setNewFolder("");
      qc.invalidateQueries({ queryKey: ["notebook-folders"] });
    },
  });

  const createNoteMut = useMutation({
    mutationFn: (tpl?: any) =>
      apiFetch("/api/v1/notebook/notes", {
        method: "POST",
        body: JSON.stringify({
          title: tpl ? `${tpl.name} Note` : "New Trading Note",
          content: tpl?.content_markdown || "## Notes\n- [ ] Key observation\n",
          entry_type: tpl?.template_type || "note",
          folder_id: folderId || null,
          template_id: tpl?.id || null,
        }),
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
        body: JSON.stringify({
          title,
          content,
          entry_type: entryType,
          folder_id: noteFolderId || null,
          trade_id: tradeId.trim() || null,
          tags_json: tags,
          is_pinned: isPinned,
          is_favorite: isFavorite,
        }),
      }),
    onMutate: () => setSaveState("saving"),
    onSuccess: () => {
      dirtyRef.current = false;
      setSaveState("saved");
      qc.invalidateQueries({ queryKey: ["notebook-notes"] });
    },
    onError: () => setSaveState("idle"),
  });

  const duplicateMut = useMutation({
    mutationFn: (id: string) => apiFetch(`/api/v1/notebook/notes/${id}/duplicate`, { method: "POST" }),
    onSuccess: (n: any) => {
      toast({ title: "Note duplicated" });
      qc.invalidateQueries({ queryKey: ["notebook-notes"] });
      setActiveId(n.id);
    },
  });

  const deleteNoteMut = useMutation({
    mutationFn: (id: string) => apiFetch(`/api/v1/notebook/notes/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      setActiveId(null);
      qc.invalidateQueries({ queryKey: ["notebook-notes"] });
    },
  });

  // Debounced autosave (1.5s after edit)
  useEffect(() => {
    if (!activeId || !dirtyRef.current) return;
    const t = setTimeout(() => {
      if (dirtyRef.current) saveNoteMut.mutate();
    }, 1500);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [title, content, entryType, noteFolderId, tradeId, tags, isPinned, isFavorite]);

  const markDirty = () => {
    dirtyRef.current = true;
    setSaveState("idle");
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
        <div>
          <h1 className="text-xl font-bold tracking-tight">Advanced Notebook</h1>
          <p className="text-xs text-muted">
            Nested folders, versioned templates, safe Markdown tables &amp; checklists, tags, favorites, duplication, and autosave.
          </p>
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          {templates.length > 0 && (
            <Select
              value=""
              onChange={(e) => {
                const tpl = templates.find((t: any) => t.id === e.target.value);
                if (tpl) createNoteMut.mutate(tpl);
              }}
              className="h-8 py-0 px-2.5 text-xs w-[170px] rounded-lg"
            >
              <option value="">From Template…</option>
              {templates.map((t: any) => (
                <option key={t.id} value={t.id}>{t.name} (v{t.version})</option>
              ))}
            </Select>
          )}
          <Button size="sm" onClick={() => createNoteMut.mutate(undefined)}>
            <Plus className="h-3.5 w-3.5" /> New Note
          </Button>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 min-h-[620px] items-start">
        {/* Nested Folders */}
        <Card className="lg:col-span-2 min-w-0 p-3 space-y-3">
          <div className="text-[11px] font-semibold text-muted uppercase">Folders</div>
          <div className="space-y-1 text-xs">
            <button
              onClick={() => { setFolderId(""); setFavoritesOnly(false); }}
              className={cn(
                "w-full text-left px-2 py-1.5 rounded-lg",
                folderId === "" && !favoritesOnly ? "bg-accent/15 text-accent font-medium" : "text-muted hover:bg-elevated"
              )}
            >
              All Notes
            </button>
            <button
              onClick={() => setFavoritesOnly((v) => !v)}
              className={cn(
                "w-full text-left px-2 py-1.5 rounded-lg flex items-center gap-1.5",
                favoritesOnly ? "bg-amber-500/15 text-amber-400 font-medium" : "text-muted hover:bg-elevated"
              )}
            >
              <Star className="h-3 w-3" /> Favorites
            </button>
            {nestedFolders.map(({ folder: f, depth }) => (
              <button
                key={f.id}
                onClick={() => { setFolderId(f.id); setFavoritesOnly(false); }}
                style={{ paddingLeft: `${8 + depth * 12}px` }}
                className={cn(
                  "w-full text-left pr-2 py-1.5 rounded-lg flex items-center gap-2",
                  folderId === f.id ? "bg-accent/15 text-accent font-medium" : "text-muted hover:bg-elevated"
                )}
              >
                <span className="h-2 w-2 rounded-full shrink-0" style={{ background: f.color }} />
                <span className="truncate">{f.name}</span>
              </button>
            ))}
          </div>
          <div className="space-y-1.5 pt-2 border-t border-border">
            <Select value={newFolderParent} onChange={(e) => setNewFolderParent(e.target.value)} className="h-7 text-[11px]">
              <option value="">Top-level folder</option>
              {nestedFolders.map(({ folder: f, depth }) => (
                <option key={f.id} value={f.id}>{"— ".repeat(depth)}{f.name}</option>
              ))}
            </Select>
            <div className="flex gap-1">
              <Input
                placeholder="New folder"
                value={newFolder}
                onChange={(e) => setNewFolder(e.target.value)}
                className="h-7 text-xs"
              />
              <Button
                size="icon"
                variant="outline"
                className="h-7 w-7 shrink-0"
                onClick={() => newFolder.trim() && addFolderMut.mutate()}
              >
                <FolderPlus className="h-3.5 w-3.5" />
              </Button>
            </div>
          </div>
        </Card>

        {/* Note list */}
        <Card className="lg:col-span-3 min-w-0 p-3 space-y-2">
          <div className="relative">
            <Search className="h-3.5 w-3.5 absolute left-2.5 top-2.5 text-muted" />
            <Input placeholder="Search notes…" value={search} onChange={(e) => setSearch(e.target.value)} className="pl-8 h-8 text-xs" />
          </div>
          <div className="relative">
            <Tag className="h-3 w-3 absolute left-2.5 top-2.5 text-muted" />
            <Input placeholder="Filter by tag…" value={tagFilter} onChange={(e) => setTagFilter(e.target.value)} className="pl-7 h-7 text-[11px]" />
          </div>
          <div className="space-y-1.5 max-h-[500px] overflow-y-auto">
            {notes.length === 0 ? (
              <p className="text-xs text-muted text-center py-8">No notes found.</p>
            ) : (
              notes.map((n: any) => (
                <button
                  key={n.id}
                  onClick={() => setActiveId(n.id)}
                  className={cn(
                    "w-full text-left rounded-lg border p-2.5 transition-colors",
                    activeId === n.id ? "border-accent bg-accent/10" : "border-border hover:bg-elevated"
                  )}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-semibold truncate">{n.title}</span>
                    <div className="flex items-center gap-1 shrink-0">
                      {n.is_favorite && <Star className="h-3 w-3 fill-amber-400 text-amber-400" />}
                      {n.is_pinned && <Pin className="h-3 w-3 text-accent" />}
                    </div>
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
        <Card className="lg:col-span-7 min-w-0 flex flex-col">
          {!activeNote ? (
            <div className="flex-1 flex flex-col items-center justify-center text-muted text-xs p-8">
              <FileText className="h-8 w-8 mb-2 opacity-40" />
              Select a note or click “New Note”.
            </div>
          ) : (
            <div className="p-4 flex flex-col flex-1 gap-3">
              <div className="flex items-center gap-1.5 flex-wrap">
                <Input
                  value={title}
                  onChange={(e) => { setTitle(e.target.value); markDirty(); }}
                  className="flex-1 min-w-[160px] font-semibold"
                />
                <Button
                  variant={isFavorite ? "primary" : "outline"}
                  size="icon"
                  title="Favorite note"
                  onClick={() => { setIsFavorite((v) => !v); markDirty(); }}
                >
                  <Star className={cn("h-3.5 w-3.5", isFavorite && "fill-current")} />
                </Button>
                <Button
                  variant={isPinned ? "primary" : "outline"}
                  size="icon"
                  title="Pin note"
                  onClick={() => { setIsPinned((p) => !p); markDirty(); }}
                >
                  <Pin className="h-3.5 w-3.5" />
                </Button>
                <Button
                  variant="outline"
                  size="icon"
                  title="Duplicate note"
                  onClick={() => duplicateMut.mutate(activeNote.id)}
                >
                  <Copy className="h-3.5 w-3.5" />
                </Button>
                <Button variant="outline" size="sm" onClick={() => setPreview((p) => !p)}>
                  {preview ? "Edit" : "Preview"}
                </Button>
                <Button size="sm" onClick={() => saveNoteMut.mutate()}>
                  <Save className="h-3.5 w-3.5" /> {saveState === "saving" ? "Saving…" : saveState === "saved" ? "Saved" : "Save"}
                </Button>
                <Button variant="danger" size="icon" onClick={() => deleteNoteMut.mutate(activeNote.id)}>
                  <Trash2 className="h-3.5 w-3.5" />
                </Button>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 text-xs">
                <div>
                  <Label>Category</Label>
                  <Select value={entryType} onChange={(e) => { setEntryType(e.target.value); markDirty(); }} className="h-8 text-xs">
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
                  <Select value={noteFolderId} onChange={(e) => { setNoteFolderId(e.target.value); markDirty(); }} className="h-8 text-xs">
                    <option value="">Unfiled</option>
                    {nestedFolders.map(({ folder: f, depth }) => (
                      <option key={f.id} value={f.id}>{"— ".repeat(depth)}{f.name}</option>
                    ))}
                  </Select>
                </div>
                <div>
                  <Label className="inline-flex items-center gap-1"><Link2 className="h-3 w-3" /> Linked Trade ID</Label>
                  <div className="flex gap-1">
                    <Input
                      value={tradeId}
                      onChange={(e) => { setTradeId(e.target.value); markDirty(); }}
                      placeholder="Optional trade ID"
                      className="h-8 text-xs font-mono"
                    />
                    {tradeId && (
                      <Link href={`/trades/${tradeId}`} className="inline-flex items-center px-2 rounded-lg border border-border text-[10px] text-accent hover:bg-elevated">
                        Open
                      </Link>
                    )}
                  </div>
                </div>
              </div>

              {/* Tags */}
              <div className="flex items-center gap-1.5 flex-wrap text-xs">
                {tags.map((tg) => (
                  <Badge key={tg} variant="outline" className="inline-flex items-center gap-1">
                    #{tg}
                    <button onClick={() => { setTags(tags.filter((x) => x !== tg)); markDirty(); }}>
                      <X className="h-2.5 w-2.5" />
                    </button>
                  </Badge>
                ))}
                <Input
                  value={tagInput}
                  onChange={(e) => setTagInput(e.target.value)}
                  placeholder="Add tag & press Enter"
                  className="h-7 text-[11px] w-[160px]"
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && tagInput.trim()) {
                      e.preventDefault();
                      const v = tagInput.trim().toLowerCase();
                      if (!tags.includes(v)) { setTags([...tags, v]); markDirty(); }
                      setTagInput("");
                    }
                  }}
                />
              </div>

              {preview ? (
                <div className="flex-1 rounded-lg border border-border bg-canvas p-4 text-xs prose-edge overflow-y-auto min-h-[360px]">
                  <ReactMarkdown remarkPlugins={[remarkGfm]}>{content || "*Empty note*"}</ReactMarkdown>
                </div>
              ) : (
                <Textarea
                  value={content}
                  onChange={(e) => { setContent(e.target.value); markDirty(); }}
                  className="flex-1 font-mono text-xs min-h-[360px]"
                  placeholder="Write using Markdown — supports tables, checklists (- [ ]), headings, bold, and lists. Safe rendering enforced."
                />
              )}
            </div>
          )}
        </Card>
      </div>
    </div>
  );
}
