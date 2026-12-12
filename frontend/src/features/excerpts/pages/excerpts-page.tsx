import { AlertDialog, Button, Flex, IconButton, Text, TextField } from "@radix-ui/themes";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, Pencil, Plus, Search, Trash2 } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { z } from "zod";

import { toast } from "@/components";
import { MobileAppSidebarTrigger, useAppShell } from "@/features/app-shell";
import { useMobileSidebarSwipe } from "@/hooks/use-mobile-sidebar-swipe";
import { deleteExcerpt, excerptImageUrl, fetchExcerpts, type Excerpt } from "@/lib/api-client";
import { writeClipboardText } from "@/lib/clipboard";
import { getPreference, setPreference } from "@/lib/local-db";

import {
  ExcerptDialog,
  type BookPair,
  type ExcerptEditorTarget,
} from "../components/excerpt-dialog";

import "./excerpts-page.css";

const LAST_BOOK_KEY = "excerpts.lastBook";
const EMPTY_BOOK: BookPair = { book_title: "", author: "" };
const bookPairSchema = z.object({ book_title: z.string(), author: z.string() });

async function readLastBook(): Promise<BookPair> {
  try {
    return bookPairSchema.parse(JSON.parse((await getPreference(LAST_BOOK_KEY)) ?? ""));
  } catch {
    return EMPTY_BOOK;
  }
}

interface ExcerptGroup extends BookPair {
  key: string;
  excerpts: Excerpt[];
}

// The API lists newest first, so each group lands at its newest excerpt and keeps that order.
function groupByBook(excerpts: Excerpt[]): ExcerptGroup[] {
  const groups = new Map<string, ExcerptGroup>();
  for (const excerpt of excerpts) {
    const key = JSON.stringify([excerpt.book_title, excerpt.author]);
    const group = groups.get(key) ?? {
      key,
      book_title: excerpt.book_title,
      author: excerpt.author,
      excerpts: [],
    };
    group.excerpts.push(excerpt);
    groups.set(key, group);
  }
  return [...groups.values()];
}

export function ExcerptsPage() {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const { closeSidebar, isMobile, isSidebarOpen, openSidebar } = useAppShell();
  const mobileSidebarSwipeHandlers = useMobileSidebarSwipe({
    isEnabled: isMobile,
    isOpen: isSidebarOpen,
    onOpen: openSidebar,
    onClose: closeSidebar,
  });
  const [searchInput, setSearchInput] = useState("");
  const [query, setQuery] = useState("");
  const [lastBook, setLastBook] = useState<BookPair>(EMPTY_BOOK);
  const [editorTarget, setEditorTarget] = useState<ExcerptEditorTarget | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<Excerpt | null>(null);

  useEffect(() => {
    void readLastBook().then(setLastBook);
  }, []);

  useEffect(() => {
    const timer = window.setTimeout(() => setQuery(searchInput.trim()), 200);
    return () => window.clearTimeout(timer);
  }, [searchInput]);

  const { data: excerpts = [], isPending } = useQuery({
    queryKey: ["excerpts", query],
    queryFn: () => fetchExcerpts(query),
    placeholderData: keepPreviousData,
  });
  const groups = useMemo(() => groupByBook(excerpts), [excerpts]);

  const deleteMutation = useMutation({
    mutationFn: deleteExcerpt,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["excerpts"] }),
    onError: () => toast.error(t("common.deleteFailed")),
  });

  const rememberBook = (book: BookPair) => {
    setLastBook(book);
    void setPreference(LAST_BOOK_KEY, JSON.stringify(book));
  };

  const copyExcerpt = async (excerpt: Excerpt) => {
    if (await writeClipboardText(excerpt.text)) {
      toast.success(t("excerpts.copied"));
    } else {
      toast.error(t("editor.copyFailed"));
    }
  };

  const addButton = (
    <Button
      size={isMobile ? "4" : "2"}
      onClick={() => setEditorTarget({ kind: "create" })}
    >
      <Plus size={16} />
      {t("excerpts.add")}
    </Button>
  );

  return (
    <Flex
      {...mobileSidebarSwipeHandlers}
      direction="column"
      className="excerpts-page mobile-sidebar-swipe-surface"
    >
      <div className="excerpts-shell">
        <header className="excerpts-header">
          <div className="excerpts-title-row">
            <MobileAppSidebarTrigger />
            <h1 className="excerpts-title">{t("excerpts.title")}</h1>
          </div>
          {!isMobile && addButton}
        </header>

        <TextField.Root
          className="excerpts-search"
          type="search"
          value={searchInput}
          placeholder={t("excerpts.search")}
          onChange={(event) => setSearchInput(event.target.value)}
        >
          <TextField.Slot>
            <Search size={16} />
          </TextField.Slot>
        </TextField.Root>

        {!isPending && groups.length === 0 ? (
          <div className="excerpts-empty">
            {query ? (
              <Text>{t("excerpts.noResults")}</Text>
            ) : (
              <>
                <Text>{t("excerpts.empty")}</Text>
                {!isMobile && addButton}
              </>
            )}
          </div>
        ) : (
          <div className="excerpts-groups">
            {groups.map((group) => (
              <section
                key={group.key}
                className="excerpts-group"
              >
                <header className="excerpts-group-header">
                  <h2 className="excerpts-group-title">
                    {group.book_title || t("excerpts.unknownBook")}
                  </h2>
                  {group.author && <Text className="excerpts-group-author">{group.author}</Text>}
                </header>
                <div className="excerpts-group-cards">
                  {group.excerpts.map((excerpt) => (
                    <article
                      key={excerpt.id}
                      className="excerpts-card"
                    >
                      {excerpt.image_key && (
                        <div className="excerpts-photo-frame">
                          <img
                            className="excerpts-photo"
                            src={excerptImageUrl(excerpt.image_key)}
                            alt=""
                          />
                        </div>
                      )}
                      <div className="excerpts-card-body">
                        <blockquote className="excerpts-quote">{excerpt.text}</blockquote>
                        {excerpt.comment && <p className="excerpts-comment">{excerpt.comment}</p>}
                        <Flex
                          justify="end"
                          gap="1"
                          className="excerpts-card-actions"
                        >
                          <IconButton
                            variant="ghost"
                            color="gray"
                            aria-label={t("excerpts.copy")}
                            onClick={() => void copyExcerpt(excerpt)}
                          >
                            <Copy size={16} />
                          </IconButton>
                          <IconButton
                            variant="ghost"
                            color="gray"
                            aria-label={t("excerpts.edit")}
                            onClick={() => setEditorTarget({ kind: "edit", excerpt })}
                          >
                            <Pencil size={16} />
                          </IconButton>
                          <IconButton
                            variant="ghost"
                            color="gray"
                            aria-label={t("excerpts.delete")}
                            onClick={() => setDeleteTarget(excerpt)}
                          >
                            <Trash2 size={16} />
                          </IconButton>
                        </Flex>
                      </div>
                    </article>
                  ))}
                </div>
              </section>
            ))}
          </div>
        )}
      </div>

      {isMobile && <div className="excerpts-mobile-add">{addButton}</div>}

      {editorTarget && (
        <ExcerptDialog
          target={editorTarget}
          lastBook={lastBook}
          onClose={() => setEditorTarget(null)}
          onCreated={rememberBook}
        />
      )}

      <AlertDialog.Root
        open={deleteTarget !== null}
        onOpenChange={(open) => {
          if (!open) setDeleteTarget(null);
        }}
      >
        <AlertDialog.Content maxWidth="420px">
          <AlertDialog.Title>{t("excerpts.deleteConfirm")}</AlertDialog.Title>
          <AlertDialog.Description
            size="2"
            color="gray"
            className="excerpts-delete-preview"
          >
            {deleteTarget?.text}
          </AlertDialog.Description>
          <Flex
            justify="end"
            gap="3"
            mt="4"
          >
            <AlertDialog.Cancel>
              <Button
                variant="soft"
                color="gray"
              >
                {t("common.cancel")}
              </Button>
            </AlertDialog.Cancel>
            <AlertDialog.Action>
              <Button
                color="red"
                onClick={() => deleteTarget && deleteMutation.mutate(deleteTarget.id)}
              >
                {t("excerpts.delete")}
              </Button>
            </AlertDialog.Action>
          </Flex>
        </AlertDialog.Content>
      </AlertDialog.Root>
    </Flex>
  );
}
