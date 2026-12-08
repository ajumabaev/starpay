"use client";

import {
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
  type ClipboardEvent,
  type FocusEvent,
  type FormEvent,
  type KeyboardEvent,
  type MouseEvent,
  type PointerEvent,
} from "react";

import { cn } from "@/lib/cn";

const DEFAULT_LENGTH = 5;
const POINTER_DRAG_SLOP_PX = 10;
const DOUBLE_TAP_MS = 320;

function getFinePointer(): boolean {
  return window.matchMedia("(pointer: fine)").matches;
}

function normalizePromoChars(raw: string, maxLen: number): string {
  return raw
    .toUpperCase()
    .replace(/[^A-Z0-9]/g, "")
    .slice(0, maxLen);
}

function normalizeCell(char: string): string {
  return normalizePromoChars(char, 1);
}

export function emptyPromoCells(len: number): string[] {
  return Array.from({ length: len }, () => "");
}

type CaretVisual = { cellIndex: number; side: "after" | "center" };

type CellSelection = { start: number; end: number };

function normalizeCellSelection(start: number, end: number, len: number): CellSelection {
  const a = Math.min(Math.max(0, start), len);
  const b = Math.min(Math.max(0, end), len);
  return { start: Math.min(a, b), end: Math.max(a, b) };
}

function selectionCollapsed(sel: CellSelection): boolean {
  return sel.start === sel.end;
}

/** Inclusive cell range [lo..hi] as half-open [lo, hi + 1); same cell → caret only. */
function selectionFromAnchorToCell(anchor: number, cell: number, len: number): CellSelection {
  const lo = Math.min(anchor, cell);
  const hi = Math.max(anchor, cell);
  if (lo === hi) {
    return { start: lo, end: lo };
  }
  return { start: lo, end: Math.min(hi + 1, len) };
}

function clearCellsInRange(cells: string[], sel: CellSelection): string[] {
  const next = [...cells];
  for (let i = sel.start; i < sel.end; i++) {
    next[i] = "";
  }
  return next;
}

function textFromSelection(cells: string[], sel: CellSelection): string {
  return cells
    .slice(sel.start, sel.end)
    .map((char) => (char ? char : " "))
    .join("");
}

function focusAfterTyping(cells: string[], typedAt: number, len: number): number {
  const nextSlot = typedAt + 1;
  if (nextSlot >= len) return typedAt;
  if (cells[nextSlot]) return typedAt;
  return nextSlot;
}

function resolveCaretVisual(focusIndex: number, cells: string[], maxLen: number): CaretVisual | null {
  if (maxLen <= 0) return null;
  const index = Math.min(Math.max(0, focusIndex), maxLen - 1);
  if (!cells[index]) {
    return { cellIndex: index, side: "center" };
  }
  return { cellIndex: index, side: "after" };
}

type PromocodeSegmentInputProps = {
  length?: number;
  disabled?: boolean;
  /** Blocks edits but keeps focus (avoids mobile keyboard flicker while submitting). */
  busy?: boolean;
  "aria-label": string;
  className?: string;
  onSlotsChange: (cells: string[]) => void;
};

/**
 * Fixed-slot promo code input: delete clears a cell without shifting neighbors.
 */
export function PromocodeSegmentInput({
  length = DEFAULT_LENGTH,
  disabled = false,
  busy = false,
  "aria-label": ariaLabel,
  className,
  onSlotsChange,
}: PromocodeSegmentInputProps) {
  const locked = disabled || busy;
  const inputId = useId();
  const containerRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const cellsRef = useRef<string[]>(emptyPromoCells(length));
  const focusRef = useRef(0);
  const selectionRef = useRef<CellSelection>({ start: 0, end: 0 });
  const selectionAnchorRef = useRef(0);
  const pointerAnchorRef = useRef<number | null>(null);
  const pointerDragRef = useRef(false);
  const pointerActiveRef = useRef(false);
  const pointerStartXRef = useRef(0);
  const lastTapAtRef = useRef(0);
  const lastTapCellRef = useRef(-1);
  const keydownHandledInputRef = useRef(false);
  const [inputReadOnly, setInputReadOnly] = useState(false);
  const inputReadOnlyRef = useRef(false);
  /** Caret index before the current range selection (for collapse after copy). */
  const lastCollapsedCaretRef = useRef(0);
  const onSlotsChangeRef = useRef(onSlotsChange);
  onSlotsChangeRef.current = onSlotsChange;

  const [cells, setCells] = useState(() => emptyPromoCells(length));
  const [focusIndex, setFocusIndex] = useState(0);
  const [selection, setSelection] = useState<CellSelection>({ start: 0, end: 0 });
  const [focused, setFocused] = useState(false);

  const hasRangeSelection = selection.start < selection.end;

  useEffect(() => {
    cellsRef.current = cells;
  }, [cells]);

  useEffect(() => {
    focusRef.current = focusIndex;
  }, [focusIndex]);

  useEffect(() => {
    selectionRef.current = selection;
  }, [selection]);

  useEffect(() => {
    onSlotsChangeRef.current(cells);
  }, [cells]);

  useEffect(() => {
    const readOnly = getFinePointer();
    inputReadOnlyRef.current = readOnly;
    setInputReadOnly(readOnly);
  }, []);

  useEffect(() => {
    if (locked || !getFinePointer()) return;
    const el = inputRef.current;
    if (!el) return;
    el.focus({ preventScroll: true });
    setFocused(true);
  }, []);

  const setCaretAt = useCallback((caret: number) => {
    const clamped = Math.min(Math.max(0, caret), length - 1);
    lastCollapsedCaretRef.current = clamped;
    selectionAnchorRef.current = clamped;
    focusRef.current = clamped;
    selectionRef.current = { start: clamped, end: clamped };
    setFocusIndex(clamped);
    setSelection({ start: clamped, end: clamped });
  }, [length]);

  const collapseSelectionAt = useCallback(
    (caret: number) => {
      setCaretAt(caret);
    },
    [setCaretAt],
  );

  useEffect(() => {
    const onDocPointerDown = (event: globalThis.PointerEvent) => {
      const root = containerRef.current;
      if (!root || root.contains(event.target as Node)) return;
      if (selectionCollapsed(selectionRef.current)) return;
      collapseSelectionAt(focusRef.current);
    };
    document.addEventListener("pointerdown", onDocPointerDown, true);
    return () => document.removeEventListener("pointerdown", onDocPointerDown, true);
  }, [collapseSelectionAt]);

  const applySelection = useCallback((sel: CellSelection, nextFocus: number) => {
    const normalized = normalizeCellSelection(sel.start, sel.end, length);
    const clampedFocus = Math.min(Math.max(0, nextFocus), length - 1);
    const wasCollapsed = selectionCollapsed(selectionRef.current);
    const isRange = normalized.start < normalized.end;
    if (wasCollapsed && isRange) {
      lastCollapsedCaretRef.current = focusRef.current;
    }
    selectionRef.current = normalized;
    focusRef.current = clampedFocus;
    setSelection(normalized);
    setFocusIndex(clampedFocus);
  }, [length]);

  const selectCellAt = useCallback(
    (cell: number) => {
      if (!cellsRef.current[cell]) {
        setCaretAt(cell);
        return;
      }
      const sel: CellSelection = { start: cell, end: cell + 1 };
      selectionAnchorRef.current = cell;
      applySelection(sel, cell);
    },
    [applySelection, setCaretAt],
  );

  const selectAllCells = useCallback(() => {
    if (!cellsRef.current.some(Boolean)) return;
    if (selectionCollapsed(selectionRef.current)) {
      lastCollapsedCaretRef.current = focusRef.current;
    }
    const sel: CellSelection = { start: 0, end: length };
    selectionAnchorRef.current = 0;
    selectionRef.current = sel;
    focusRef.current = length - 1;
    setSelection(sel);
    setFocusIndex(length - 1);
    inputRef.current?.focus({ preventScroll: true });
  }, [length]);

  const isSelectAllKey = useCallback((event: KeyboardEvent) => {
    return (
      (event.ctrlKey || event.metaKey) &&
      !event.altKey &&
      (event.key.toLowerCase() === "a" || event.code === "KeyA")
    );
  }, []);

  const commitCells = useCallback(
    (next: string[], nextFocus: number) => {
      const clampedFocus = Math.min(Math.max(0, nextFocus), length - 1);
      cellsRef.current = next;
      focusRef.current = clampedFocus;
      selectionAnchorRef.current = clampedFocus;
      selectionRef.current = { start: clampedFocus, end: clampedFocus };
      lastCollapsedCaretRef.current = clampedFocus;
      setCells(next);
      setFocusIndex(clampedFocus);
      setSelection({ start: clampedFocus, end: clampedFocus });
    },
    [length],
  );

  const cellFromClientX = useCallback(
    (clientX: number) => {
      const root = containerRef.current;
      if (!root) return focusRef.current;
      const segments = root.querySelectorAll<HTMLElement>("[data-segment-index]");
      for (let i = 0; i < segments.length; i++) {
        const rect = segments[i].getBoundingClientRect();
        if (clientX < rect.left) return i;
        if (clientX <= rect.right) return i;
      }
      return length - 1;
    },
    [length],
  );

  const eraseSelectionIfAny = useCallback(() => {
    const sel = selectionRef.current;
    if (selectionCollapsed(sel)) return null;
    const next = clearCellsInRange(cellsRef.current, sel);
    return { next, caret: sel.start };
  }, []);

  const applyBackspace = useCallback(() => {
    const erased = eraseSelectionIfAny();
    if (erased) {
      commitCells(erased.next, erased.caret);
      return;
    }

    const snapshot = cellsRef.current;
    const idx = focusRef.current;
    const next = [...snapshot];
    let nextFocus = idx;
    if (next[idx]) {
      next[idx] = "";
    } else if (idx > 0) {
      nextFocus = idx - 1;
      next[nextFocus] = "";
    }
    commitCells(next, nextFocus);
  }, [commitCells, eraseSelectionIfAny]);

  const insertCharacter = useCallback(
    (raw: string) => {
      if (locked) return;
      const ch = normalizeCell(raw);
      if (!ch) return;

      const sel = selectionRef.current;
      let next = [...cellsRef.current];
      let insertAt = focusRef.current;

      if (!selectionCollapsed(sel)) {
        // Highlighted range (incl. one filled cell): type replaces selection.
        next = clearCellsInRange(next, sel);
        insertAt = sel.start;
      } else if (next[insertAt]) {
        // Caret on a filled cell with no selection — do not overwrite in place.
        return;
      }

      next[insertAt] = ch;
      commitCells(next, focusAfterTyping(next, insertAt, length));
    },
    [commitCells, locked, length],
  );

  const applyDelete = useCallback(() => {
    const erased = eraseSelectionIfAny();
    if (erased) {
      commitCells(erased.next, erased.caret);
      return;
    }

    const idx = focusRef.current;
    const next = [...cellsRef.current];
    if (next[idx]) {
      next[idx] = "";
    }
    commitCells(next, idx);
  }, [commitCells, eraseSelectionIfAny]);

  const onInputKeyDown = useCallback(
    (event: KeyboardEvent<HTMLInputElement>) => {
      if (locked) return;

      if (isSelectAllKey(event)) {
        event.preventDefault();
        event.stopPropagation();
        selectAllCells();
        return;
      }

      if (event.key === "Backspace") {
        event.preventDefault();
        applyBackspace();
        return;
      }

      if (event.key === "Delete") {
        event.preventDefault();
        applyDelete();
        return;
      }

      if (event.key === "ArrowLeft") {
        event.preventDefault();
        const nextPos = Math.max(0, focusRef.current - 1);
        if (event.shiftKey && cellsRef.current[focusRef.current]) {
          if (selectionCollapsed(selectionRef.current)) {
            selectionAnchorRef.current = focusRef.current;
          }
          applySelection(
            selectionFromAnchorToCell(selectionAnchorRef.current, nextPos, length),
            nextPos,
          );
        } else {
          commitCells(cellsRef.current, nextPos);
        }
        return;
      }

      if (event.key === "ArrowRight") {
        event.preventDefault();
        const nextPos = Math.min(length - 1, focusRef.current + 1);
        if (event.shiftKey && cellsRef.current[focusRef.current]) {
          if (selectionCollapsed(selectionRef.current)) {
            selectionAnchorRef.current = focusRef.current;
          }
          applySelection(
            selectionFromAnchorToCell(selectionAnchorRef.current, nextPos, length),
            nextPos,
          );
        } else {
          commitCells(cellsRef.current, nextPos);
        }
        return;
      }

      if (event.key === "Home") {
        event.preventDefault();
        if (event.shiftKey && cellsRef.current[focusRef.current]) {
          if (selectionCollapsed(selectionRef.current)) {
            selectionAnchorRef.current = focusRef.current;
          }
          applySelection(
            selectionFromAnchorToCell(selectionAnchorRef.current, 0, length),
            0,
          );
        } else {
          commitCells(cellsRef.current, 0);
        }
        return;
      }

      if (event.key === "End") {
        event.preventDefault();
        const last = length - 1;
        if (event.shiftKey && cellsRef.current[focusRef.current]) {
          if (selectionCollapsed(selectionRef.current)) {
            selectionAnchorRef.current = focusRef.current;
          }
          applySelection(
            selectionFromAnchorToCell(selectionAnchorRef.current, last, length),
            last,
          );
        } else {
          commitCells(cellsRef.current, last);
        }
        return;
      }

      if (event.key.length === 1 && !event.ctrlKey && !event.metaKey && !event.altKey) {
        const ch = normalizeCell(event.key);
        if (!ch) return;
        event.preventDefault();
        keydownHandledInputRef.current = true;
        insertCharacter(event.key);
        window.requestAnimationFrame(() => {
          keydownHandledInputRef.current = false;
        });
      }
    },
    [
      applyBackspace,
      applyDelete,
      applySelection,
      commitCells,
      insertCharacter,
      isSelectAllKey,
      length,
      locked,
      selectAllCells,
    ],
  );

  const onPaste = useCallback(
    (event: ClipboardEvent<HTMLInputElement>) => {
      event.preventDefault();
      if (locked) return;
      const text = normalizePromoChars(event.clipboardData.getData("text") ?? "", length);
      if (!text) return;

      const sel = selectionRef.current;
      let next = [...cellsRef.current];
      let slot = focusRef.current;

      if (!selectionCollapsed(sel)) {
        next = clearCellsInRange(next, sel);
        slot = sel.start;
      }

      for (const ch of text) {
        while (slot < length && next[slot]) slot += 1;
        if (slot >= length) break;
        next[slot] = ch;
        slot += 1;
      }
      let lastFilled = -1;
      for (let i = 0; i < next.length; i++) {
        if (next[i]) lastFilled = i;
      }
      const nextFocus =
        lastFilled >= 0 ? Math.min(lastFilled + 1, length - 1) : focusRef.current;
      commitCells(next, nextFocus);
    },
    [commitCells, locked, length],
  );

  const onCopy = useCallback(
    (event: ClipboardEvent<HTMLInputElement>) => {
      const sel = selectionRef.current;
      if (selectionCollapsed(sel)) return;
      event.preventDefault();
      event.clipboardData.setData("text/plain", textFromSelection(cellsRef.current, sel));
      collapseSelectionAt(lastCollapsedCaretRef.current);
    },
    [collapseSelectionAt],
  );

  const onCut = useCallback(
    (event: ClipboardEvent<HTMLInputElement>) => {
      if (locked) return;
      const sel = selectionRef.current;
      if (selectionCollapsed(sel)) return;
      event.preventDefault();
      event.clipboardData.setData("text/plain", textFromSelection(cellsRef.current, sel));
      const next = clearCellsInRange(cellsRef.current, sel);
      commitCells(next, sel.start);
    },
    [commitCells, locked],
  );

  const onInputPointerDown = useCallback(
    (event: PointerEvent<HTMLInputElement>) => {
      if (locked) return;
      const cell = cellFromClientX(event.clientX);
      pointerAnchorRef.current = cell;
      pointerDragRef.current = false;
      pointerActiveRef.current = true;
      pointerStartXRef.current = event.clientX;
      event.currentTarget.setPointerCapture(event.pointerId);
      if (
        event.shiftKey &&
        cellsRef.current[focusRef.current] &&
        (cellsRef.current[cell] || !selectionCollapsed(selectionRef.current))
      ) {
        const anchor = selectionCollapsed(selectionRef.current)
          ? focusRef.current
          : selectionAnchorRef.current;
        selectionAnchorRef.current = anchor;
        applySelection(selectionFromAnchorToCell(anchor, cell, length), cell);
      } else {
        selectionAnchorRef.current = cell;
        setCaretAt(cell);
      }
      inputRef.current?.focus({ preventScroll: true });
    },
    [applySelection, cellFromClientX, length, locked, setCaretAt],
  );

  const onInputPointerMove = useCallback(
    (event: PointerEvent<HTMLInputElement>) => {
      if (locked || pointerAnchorRef.current === null || !pointerActiveRef.current) return;
      const buttonDown = (event.buttons & 1) !== 0;
      const touchDrag = event.pointerType === "touch" && pointerActiveRef.current;
      if (!buttonDown && !touchDrag) return;
      if (Math.abs(event.clientX - pointerStartXRef.current) < POINTER_DRAG_SLOP_PX) return;
      const anchor = pointerAnchorRef.current;
      const cell = cellFromClientX(event.clientX);
      if (cell === anchor) return;
      pointerDragRef.current = true;
      selectionAnchorRef.current = anchor;
      applySelection(selectionFromAnchorToCell(anchor, cell, length), cell);
    },
    [applySelection, cellFromClientX, length, locked],
  );

  const onInputPointerUp = useCallback(
    (event: PointerEvent<HTMLInputElement>) => {
      if (locked) return;
      if (event.currentTarget.hasPointerCapture(event.pointerId)) {
        event.currentTarget.releasePointerCapture(event.pointerId);
      }
      pointerAnchorRef.current = null;
      pointerActiveRef.current = false;
      const cell = cellFromClientX(event.clientX);
      if (!pointerDragRef.current) {
        const now = Date.now();
        if (
          event.pointerType === "touch" &&
          now - lastTapAtRef.current < DOUBLE_TAP_MS &&
          lastTapCellRef.current === cell
        ) {
          lastTapAtRef.current = 0;
          lastTapCellRef.current = -1;
          selectCellAt(cell);
        } else {
          lastTapAtRef.current = now;
          lastTapCellRef.current = cell;
          if (selectionCollapsed(selectionRef.current)) {
            setCaretAt(cell);
          }
        }
      } else if (!selectionCollapsed(selectionRef.current)) {
        inputRef.current?.focus({ preventScroll: true });
      }
      pointerDragRef.current = false;
    },
    [cellFromClientX, locked, selectCellAt, setCaretAt],
  );

  const onInputDoubleClick = useCallback(
    (event: MouseEvent<HTMLInputElement>) => {
      if (locked) return;
      event.preventDefault();
      pointerDragRef.current = false;
      selectCellAt(cellFromClientX(event.clientX));
      inputRef.current?.focus({ preventScroll: true });
    },
    [cellFromClientX, locked, selectCellAt],
  );

  const focusInput = useCallback(() => {
    inputRef.current?.focus({ preventScroll: true });
    setFocused(true);
  }, []);

  const onFocus = useCallback((_event: FocusEvent<HTMLInputElement>) => {
    setFocused(true);
  }, []);

  const onBlur = useCallback(() => {
    setFocused(false);
    if (!selectionCollapsed(selectionRef.current)) {
      collapseSelectionAt(focusRef.current);
    }
  }, [collapseSelectionAt]);

  const onBeforeInput = useCallback(
    (event: FormEvent<HTMLInputElement>) => {
      const native = event.nativeEvent as InputEvent;
      const inputType = native.inputType;
      if (
        inputType === "deleteContentBackward" ||
        inputType === "deleteContentForward" ||
        inputType === "deleteByCut"
      ) {
        event.preventDefault();
        return;
      }
      if (
        inputType === "insertText" ||
        inputType === "insertCompositionText" ||
        inputType === "insertReplacementText"
      ) {
        event.preventDefault();
        if (keydownHandledInputRef.current) return;
        const data = native.data;
        if (data) insertCharacter(data);
      }
    },
    [insertCharacter],
  );

  useEffect(() => {
    const el = inputRef.current;
    if (!el) return;
    const onNativeInput = (event: Event) => {
      if (inputReadOnlyRef.current || locked) return;
      const native = event as InputEvent;
      const type = native.inputType ?? "";
      if (!type.startsWith("insert")) return;
      if (keydownHandledInputRef.current) return;
      const data = native.data;
      if (!data) return;
      event.preventDefault();
      insertCharacter(data);
      el.value = "";
    };
    el.addEventListener("input", onNativeInput);
    return () => el.removeEventListener("input", onNativeInput);
  }, [insertCharacter, locked]);

  const onContainerKeyDownCapture = useCallback(
    (event: KeyboardEvent<HTMLDivElement>) => {
      if (locked || !isSelectAllKey(event)) return;
      if (!cellsRef.current.some(Boolean)) return;
      event.preventDefault();
      event.stopPropagation();
      selectAllCells();
    },
    [isSelectAllKey, locked, selectAllCells],
  );

  return (
    <div
      ref={containerRef}
      className={cn("relative", className)}
      onKeyDownCapture={onContainerKeyDownCapture}
      onPointerDown={(event) => {
        if (locked) return;
        if (event.target !== inputRef.current) focusInput();
      }}
    >
      <label htmlFor={inputId} className="sr-only">
        {ariaLabel}
      </label>

      <div className="pointer-events-none flex justify-center gap-2" aria-hidden>
        {cells.map((char, index) => {
          const caret =
            focused && !hasRangeSelection ? resolveCaretVisual(focusIndex, cells, length) : null;
          const caretActive = caret?.cellIndex === index;
          const segmentSelected =
            hasRangeSelection &&
            Boolean(char) &&
            index >= selection.start &&
            index < selection.end;

          return (
            <div
              key={index}
              data-segment-index={index}
              className={cn(
                "relative flex h-12 min-w-0 flex-1 max-w-[3.25rem] items-center justify-center",
                "rounded-2xl text-base font-semibold",
                segmentSelected
                  ? "!border !border-solid !border-primary bg-primary/15 text-primary"
                  : cn(
                      "border border-border bg-surface text-foreground",
                      caretActive && "border-primary ring-1 ring-primary/30",
                    ),
                locked && "opacity-60",
              )}
            >
              <span className={cn("tabular-nums", segmentSelected && "text-primary")}>{char}</span>
              {caretActive && caret ? (
                <span
                  className={cn(
                    "pointer-events-none absolute top-1/2 h-5 w-0.5 -translate-y-1/2 rounded-full bg-primary",
                    caret.side === "after" && "right-2.5",
                    caret.side === "center" && "left-1/2 -translate-x-1/2",
                  )}
                />
              ) : null}
            </div>
          );
        })}
      </div>

      <input
        id={inputId}
        ref={inputRef}
        type="text"
        inputMode="text"
        autoCapitalize="characters"
        autoComplete="off"
        autoCorrect="off"
        spellCheck={false}
        disabled={disabled}
        readOnly={inputReadOnly}
        aria-busy={busy || undefined}
        enterKeyHint="done"
        value=""
        onChange={() => {}}
        onBeforeInput={onBeforeInput}
        onKeyDown={onInputKeyDown}
        onPaste={onPaste}
        onCopy={onCopy}
        onCut={onCut}
        onPointerDown={onInputPointerDown}
        onPointerMove={onInputPointerMove}
        onPointerUp={onInputPointerUp}
        onDoubleClick={onInputDoubleClick}
        onFocus={onFocus}
        onBlur={onBlur}
        aria-label={ariaLabel}
        className="absolute inset-0 z-10 h-full w-full cursor-text touch-manipulation text-base opacity-0 focus:outline-none [caret-color:transparent]"
      />
    </div>
  );
}

export const PROMOCODE_SEGMENT_LENGTH = DEFAULT_LENGTH;