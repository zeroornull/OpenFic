import { Button, Checkbox, Dialog, Flex, Text, TextArea, TextField } from "@radix-ui/themes";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Camera, ImagePlus, Images } from "lucide-react";
import { useEffect, useRef, useState, type ChangeEvent } from "react";
import { useTranslation } from "react-i18next";

import { toast } from "@/components";
import { useAppShell } from "@/features/app-shell";
import {
  createExcerpts,
  deleteExcerptPhoto,
  excerptErrorMessage,
  excerptImageUrl,
  recognizeExcerptPhoto,
  saveExcerpt,
  uploadExcerptPhoto,
  type Excerpt,
  type ExcerptInput,
} from "@/lib/api-client";

import { ExcerptPhotoError, prepareExcerptPhoto } from "../lib/prepare-excerpt-photo";
import { splitExcerptLines } from "../lib/split-excerpt-lines";

const MAX_SPLIT_SENTENCES = 50;

export type BookPair = Pick<Excerpt, "book_title" | "author">;

export type ExcerptEditorTarget = { kind: "create" } | { kind: "edit"; excerpt: Excerpt };

interface SplitChoice {
  text: string;
  checked: boolean;
}

interface ExcerptDialogProps {
  target: ExcerptEditorTarget;
  lastBook: BookPair;
  onClose: () => void;
  onCreated: (book: BookPair) => void;
}

export function ExcerptDialog({ target, lastBook, onClose, onCreated }: ExcerptDialogProps) {
  const { t } = useTranslation();
  const { isMobile } = useAppShell();
  const queryClient = useQueryClient();
  const editing = target.kind === "edit" ? target.excerpt : null;
  const [draft, setDraft] = useState<ExcerptInput>(() =>
    editing
      ? {
          text: editing.text,
          book_title: editing.book_title,
          author: editing.author,
          comment: editing.comment,
          image_key: editing.image_key,
        }
      : { ...lastBook, text: "", comment: "", image_key: "" },
  );
  const [photoFile, setPhotoFile] = useState<File | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  useEffect(() => {
    return () => {
      if (previewUrl) URL.revokeObjectURL(previewUrl);
    };
  }, [previewUrl]);
  const [splitChoices, setSplitChoices] = useState<SplitChoice[] | null>(null);
  const [isRecognizing, setIsRecognizing] = useState(false);
  const cameraInputRef = useRef<HTMLInputElement>(null);
  const albumInputRef = useRef<HTMLInputElement>(null);
  const saveLocked = useRef(false);

  const saveMutation = useMutation({
    mutationFn: async (texts: string[] | null): Promise<unknown> => {
      let imageKey = draft.image_key;
      let uploadedKey = "";
      if (photoFile) {
        uploadedKey = (await uploadExcerptPhoto(photoFile)).image_key;
        imageKey = uploadedKey;
      }
      const payload = { ...draft, image_key: imageKey };
      try {
        return texts
          ? await createExcerpts({
              book_title: payload.book_title,
              author: payload.author,
              comment: payload.comment,
              image_key: payload.image_key,
              texts,
            })
          : await saveExcerpt(payload, editing?.id);
      } catch (error) {
        if (uploadedKey) await deleteExcerptPhoto(uploadedKey).catch(() => undefined);
        throw error;
      }
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["excerpts"] });
      if (!editing) {
        onCreated({ book_title: draft.book_title.trim(), author: draft.author.trim() });
      }
      onClose();
    },
    onError: (error) => toast.error(excerptErrorMessage(error, t("excerpts.saveFailed"))),
    onSettled: () => {
      saveLocked.current = false;
    },
  });

  const updateDraft = (field: keyof ExcerptInput, value: string) =>
    setDraft((current) => ({ ...current, [field]: value }));

  const handleImage = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file || isRecognizing) return;
    let prepared: File;
    try {
      prepared = await prepareExcerptPhoto(file);
    } catch (error) {
      const tooLarge = error instanceof ExcerptPhotoError && error.code === "too-large";
      toast.error(t(tooLarge ? "excerpts.photoTooLarge" : "excerpts.photoUnsupported"));
      return;
    }
    setIsRecognizing(true);
    try {
      const recognized = await recognizeExcerptPhoto(prepared);
      setPhotoFile(prepared);
      setPreviewUrl((current) => {
        if (current) URL.revokeObjectURL(current);
        return URL.createObjectURL(prepared);
      });
      const text = recognized.text.trim();
      if (!text) {
        toast.error(t("excerpts.recognizeFailed"));
        return;
      }
      let replaced = false;
      setDraft((current) => {
        if (current.text.trim()) return current;
        replaced = true;
        return { ...current, text };
      });
      if (replaced) setSplitChoices(null);
    } catch (error) {
      toast.error(excerptErrorMessage(error, t("excerpts.photoFailed")));
    } finally {
      setIsRecognizing(false);
    }
  };

  const toggleSplit = () =>
    setSplitChoices((current) =>
      current ? null : splitExcerptLines(draft.text).map((text) => ({ text, checked: true })),
    );

  const setChoiceChecked = (index: number, checked: boolean) =>
    setSplitChoices(
      (current) =>
        current &&
        current.map((choice, choiceIndex) =>
          choiceIndex === index ? { ...choice, checked } : choice,
        ),
    );

  const selectedSplitTexts = splitChoices
    ?.filter((choice) => choice.checked)
    .map((choice) => choice.text);
  const splitCount = selectedSplitTexts?.length ?? 0;
  const tooManySplits = splitChoices !== null && splitCount > MAX_SPLIT_SENTENCES;
  const saveDisabled =
    saveMutation.isPending ||
    isRecognizing ||
    tooManySplits ||
    (splitChoices ? splitCount === 0 : !draft.text.trim());

  const handleSave = () => {
    if (saveDisabled || saveLocked.current) return;
    saveLocked.current = true;
    if (!splitChoices) {
      saveMutation.mutate(null);
      return;
    }
    saveMutation.mutate(selectedSplitTexts ?? []);
  };

  const photoButtonProps = {
    variant: "soft",
    color: "gray",
    disabled: isRecognizing,
  } as const;

  return (
    <Dialog.Root
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
    >
      <Dialog.Content
        maxWidth="560px"
        aria-describedby={undefined}
      >
        <Dialog.Title>{editing ? t("excerpts.edit") : t("excerpts.add")}</Dialog.Title>
        <Flex
          direction="column"
          gap="3"
        >
          <Flex
            direction={isMobile ? "column" : "row"}
            gap="3"
          >
            <label className="excerpts-field">
              <Text
                size="2"
                weight="medium"
              >
                {t("excerpts.bookTitle")}
              </Text>
              <TextField.Root
                value={draft.book_title}
                maxLength={200}
                onChange={(event) => updateDraft("book_title", event.target.value)}
              />
            </label>
            <label className="excerpts-field">
              <Text
                size="2"
                weight="medium"
              >
                {t("excerpts.author")}
              </Text>
              <TextField.Root
                value={draft.author}
                maxLength={200}
                onChange={(event) => updateDraft("author", event.target.value)}
              />
            </label>
          </Flex>

          {!editing && (
            <Flex
              align="center"
              gap="2"
              wrap="wrap"
            >
              {isMobile ? (
                <>
                  <Button
                    {...photoButtonProps}
                    size="4"
                    onClick={() => cameraInputRef.current?.click()}
                  >
                    <Camera size={18} />
                    {t("excerpts.camera")}
                  </Button>
                  <Button
                    {...photoButtonProps}
                    size="4"
                    onClick={() => albumInputRef.current?.click()}
                  >
                    <Images size={18} />
                    {t("excerpts.album")}
                  </Button>
                  <input
                    ref={cameraInputRef}
                    type="file"
                    accept="image/*"
                    capture="environment"
                    hidden
                    onChange={handleImage}
                  />
                </>
              ) : (
                <Button
                  {...photoButtonProps}
                  onClick={() => albumInputRef.current?.click()}
                >
                  <ImagePlus size={16} />
                  {t("excerpts.chooseImage")}
                </Button>
              )}
              <input
                ref={albumInputRef}
                type="file"
                accept="image/*"
                hidden
                onChange={handleImage}
              />
              {isRecognizing && (
                <Text
                  size="2"
                  color="gray"
                >
                  {t("excerpts.recognizing")}
                </Text>
              )}
            </Flex>
          )}

          {(previewUrl || editing?.image_key) && (
            <img
              className="excerpts-photo"
              src={previewUrl ?? excerptImageUrl(editing?.image_key ?? "")}
              alt=""
            />
          )}

          <div className="excerpts-field">
            <Flex
              align="center"
              justify="between"
              gap="2"
            >
              <Text
                as="label"
                htmlFor="excerpt-text"
                size="2"
                weight="medium"
              >
                {t("excerpts.text")}
              </Text>
              {!editing && draft.text.trim() !== "" && (
                <Button
                  size="1"
                  variant={splitChoices ? "solid" : "soft"}
                  color="gray"
                  onClick={toggleSplit}
                >
                  {t("excerpts.split")}
                </Button>
              )}
            </Flex>
            {splitChoices ? (
              <div className="excerpts-split-list">
                <Text
                  size="1"
                  color="gray"
                >
                  {t("excerpts.splitHint")}
                </Text>
                {tooManySplits && (
                  <Text
                    size="1"
                    color="red"
                  >
                    {t("excerpts.tooMany")}
                  </Text>
                )}
                {splitChoices.map((choice, index) => (
                  <Text
                    key={index}
                    as="label"
                    size="2"
                  >
                    <Flex gap="2">
                      <Checkbox
                        checked={choice.checked}
                        onCheckedChange={(checked) => setChoiceChecked(index, checked === true)}
                      />
                      <span className="excerpts-split-text">{choice.text}</span>
                    </Flex>
                  </Text>
                ))}
              </div>
            ) : (
              <TextArea
                id="excerpt-text"
                className="excerpts-text-input"
                value={draft.text}
                rows={6}
                resize="vertical"
                maxLength={8000}
                onChange={(event) => updateDraft("text", event.target.value)}
              />
            )}
          </div>

          <label className="excerpts-field">
            <Text
              size="2"
              weight="medium"
            >
              {t("excerpts.comment")}
            </Text>
            <TextArea
              value={draft.comment}
              rows={2}
              resize="vertical"
              maxLength={2000}
              onChange={(event) => updateDraft("comment", event.target.value)}
            />
          </label>
        </Flex>

        <Flex
          justify="end"
          gap="3"
          mt="5"
        >
          <Dialog.Close>
            <Button
              variant="soft"
              color="gray"
            >
              {t("common.cancel")}
            </Button>
          </Dialog.Close>
          <Button
            loading={saveMutation.isPending}
            disabled={saveDisabled}
            onClick={handleSave}
          >
            {t("excerpts.save")}
          </Button>
        </Flex>
      </Dialog.Content>
    </Dialog.Root>
  );
}
