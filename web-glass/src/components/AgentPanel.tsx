/** پنل دستیار هوشمند — چت استریمینگ + ورودی صوتی */
import { useCallback, useEffect, useRef, useState } from "react";
import {
  api, CANCEL_TEXT_DEFAULT, CONFIRM_TEXT_DEFAULT, isAbortError, streamAgent, transcribeAudio,
} from "../api";
import { useApp } from "../store";
import { AgentMark, Icon } from "./Icon";
import { faNum } from "../utils/fa";
import type { AgentMessage } from "../types";

const SUGGESTIONS = [
  "ورود دستی فردا ساعت ۸:۳۰ ثبت کن",
  "برای فردا مرخصی روزانه درخواست بده",
  "امروز چه کارهایی باید انجام دهم؟",
  "کسر کار ۳۰ دقیقه با دلیل جلسه بیرون از شرکت بزن",
];

/**
 * پشتیبان برای پیام‌های تاریخچه (رویداد confirm_required ذخیره نمی‌شود):
 * آیا پیام دستیار منتظر «تأیید» / «لغو» کاربر است؟
 */
function asksForConfirm(text: string): boolean {
  return /ت[أا]یید/.test(text) && /لغو/.test(text);
}

/** دکمه‌های تأیید/لغو برای آخرین پیام (یا null) */
function confirmFor(last: AgentMessage | undefined, now: number) {
  if (!last || last.role !== "assistant" || last.streaming) return null;
  if (last.confirm) {
    /* رویداد صریح سرور: فقط تا زمان انقضا */
    if (last.confirm.expiresAt !== null && now >= last.confirm.expiresAt) return null;
    return { confirmText: last.confirm.confirmText, cancelText: last.confirm.cancelText };
  }
  if (!last.error && asksForConfirm(last.text)) {
    return { confirmText: CONFIRM_TEXT_DEFAULT, cancelText: CANCEL_TEXT_DEFAULT };
  }
  return null;
}

export function AgentPanel() {
  const { agentOpen, setAgentOpen, aiProvider, currentBoardId, refresh, toast, loadStats, reloadSettings } =
    useApp();
  const [messages, setMessages] = useState<AgentMessage[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [recording, setRecording] = useState(false);
  const [transcribing, setTranscribing] = useState(false);
  const [recSeconds, setRecSeconds] = useState(0);
  const listRef = useRef<HTMLDivElement>(null);
  const taRef = useRef<HTMLTextAreaElement>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const recTimer = useRef<number | null>(null);
  const recPhase = useRef<"idle" | "recording" | "transcribing">("idle");
  /* بردی که تاریخچه‌اش در پنل است (undefined = هنوز بارگذاری نشده) */
  const historyBoard = useRef<number | null | undefined>(undefined);
  /* رندر دوباره هنگام انقضای درخواست تأیید */
  const [, setExpiryTick] = useState(0);
  const streamAbort = useRef<AbortController | null>(null);

  useEffect(() => {
    return () => {
      streamAbort.current?.abort();
      if (recTimer.current) window.clearInterval(recTimer.current);
      const rec = recorderRef.current;
      if (rec && rec.state !== "inactive") {
        rec.onstop = null;
        rec.stop();
      }
      rec?.stream.getTracks().forEach((t) => t.stop());
    };
  }, []);

  const endRef = useRef<HTMLDivElement>(null);

  const scrollDown = useCallback(() => {
    const run = () => {
      const el = listRef.current;
      if (el) el.scrollTop = el.scrollHeight;
    };
    requestAnimationFrame(() => {
      run();
      requestAnimationFrame(run);
    });
  }, []);

  /* تاریخچه گفتگو — با عوض شدن برد دوباره بارگذاری می‌شود (پس از پایان استریم جاری) */
  useEffect(() => {
    if (!agentOpen || busy || historyBoard.current === currentBoardId) return;
    const boardId = currentBoardId;
    const ctrl = new AbortController();
    api
      .agentHistory(boardId, ctrl.signal)
      .then((rows) => {
        historyBoard.current = boardId;
        const msgs: AgentMessage[] = (rows || [])
          .map((r) => ({
            role: r.role === "user" ? ("user" as const) : ("assistant" as const),
            text: r.text || r.content || "",
          }))
          .filter((m) => m.text.trim());
        setMessages(msgs);
        scrollDown();
      })
      .catch(() => {
        /* خطا: در باز شدن/تغییر بعدی دوباره تلاش می‌شود */
      });
    return () => ctrl.abort();
  }, [agentOpen, busy, currentBoardId, scrollDown]);

  useEffect(() => {
    if (!agentOpen) return;
    scrollDown();
    const t1 = window.setTimeout(scrollDown, 40);
    const t2 = window.setTimeout(scrollDown, 220);
    return () => {
      window.clearTimeout(t1);
      window.clearTimeout(t2);
    };
  }, [agentOpen, messages, scrollDown]);

  /* پنهان کردن دکمه‌های تأیید پس از expires_in */
  const lastExpiry = messages[messages.length - 1]?.confirm?.expiresAt ?? null;
  useEffect(() => {
    if (lastExpiry === null) return;
    const ms = lastExpiry - Date.now();
    if (ms <= 0) return;
    const t = window.setTimeout(() => setExpiryTick((x) => x + 1), ms + 50);
    return () => window.clearTimeout(t);
  }, [lastExpiry]);

  const send = async (raw?: string) => {
    const msg = (raw ?? input).trim();
    /* قفل همزمان: دو کلیک/Enter پشت‌سرهم پیش از رندر دوباره ارسال نشود */
    if (!msg || busy || streamAbort.current) return;
    setInput("");
    if (taRef.current) taRef.current.style.height = "auto";
    setMessages((m) => [...m, { role: "user", text: msg }]);
    setBusy(true);
    setMessages((m) => [...m, { role: "assistant", text: "", streaming: true }]);
    const ctrl = new AbortController();
    streamAbort.current = ctrl;
    try {
      await streamAgent(
        msg,
        currentBoardId,
        aiProvider,
        (full) => {
          setMessages((m) => {
            const copy = [...m];
            const last = copy[copy.length - 1];
            if (last?.role === "assistant") copy[copy.length - 1] = { ...last, text: full };
            return copy;
          });
          scrollDown();
        },
        {
          signal: ctrl.signal,
          /* event: confirm_required → دکمه‌ها روی همین پاسخ؛ خلاصه جداگانه به‌صورت متن استریم می‌شود */
          onConfirmRequired: (ev) => {
            const confirm = {
              confirmText: ev.confirmText,
              cancelText: ev.cancelText,
              expiresAt: ev.expiresIn ? Date.now() + ev.expiresIn * 1000 : null,
            };
            setMessages((m) => {
              const copy = [...m];
              const last = copy[copy.length - 1];
              if (last?.role === "assistant") copy[copy.length - 1] = { ...last, confirm };
              return copy;
            });
          },
        },
      );
    } catch (e) {
      if (isAbortError(e) && ctrl.signal.aborted) return; /* پنل بسته/حذف شد */
      setMessages((m) => {
        const copy = [...m];
        const last = copy[copy.length - 1];
        if (last?.role === "assistant")
          copy[copy.length - 1] = {
            ...last,
            /* اگر بخشی از پاسخ رسیده بود حفظ شود */
            text: [last.text, e instanceof Error ? e.message : "خطا در ارتباط با دستیار"]
              .filter(Boolean)
              .join("\n"),
            error: true,
          };
        return copy;
      });
    } finally {
      if (streamAbort.current === ctrl) streamAbort.current = null;
      setMessages((m) => {
        const copy = [...m];
        const last = copy[copy.length - 1];
        if (last?.streaming) copy[copy.length - 1] = { ...last, streaming: false };
        return copy;
      });
      setBusy(false);
      await refresh();
      void loadStats();
      void reloadSettings();
    }
  };

  /* ── ضبط صدا: کلیک برای شروع، کلیک دوباره برای توقف و نوشتن متن در جعبه ── */
  const fitInput = () => {
    const ta = taRef.current;
    if (!ta) return;
    ta.style.height = "auto";
    ta.style.height = `${Math.min(ta.scrollHeight, 120)}px`;
    ta.focus();
  };

  const startRec = async () => {
    if (recPhase.current !== "idle") return;
    recPhase.current = "recording";
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const mime = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4"].find((t) =>
        MediaRecorder.isTypeSupported(t),
      );
      const rec = mime ? new MediaRecorder(stream, { mimeType: mime }) : new MediaRecorder(stream);
      chunksRef.current = [];
      rec.ondataavailable = (e) => {
        if (e.data.size) chunksRef.current.push(e.data);
      };
      recorderRef.current = rec;
      rec.start();
      setRecording(true);
      setRecSeconds(0);
      recTimer.current = window.setInterval(() => setRecSeconds((s) => s + 1), 1000);
    } catch {
      recPhase.current = "idle";
      toast("دسترسی به میکروفون داده نشد", "error");
    }
  };

  const stopRec = () => {
    const rec = recorderRef.current;
    if (recPhase.current !== "recording" || !rec) return;
    recPhase.current = "transcribing";
    setRecording(false);
    setTranscribing(true);
    if (recTimer.current) {
      window.clearInterval(recTimer.current);
      recTimer.current = null;
    }
    rec.onstop = async () => {
      const type = rec.mimeType || "audio/webm";
      const blob = new Blob(chunksRef.current, { type });
      rec.stream.getTracks().forEach((t) => t.stop());
      recorderRef.current = null;
      try {
        const text = (await transcribeAudio(blob)).trim();
        if (text) {
          setInput((prev) => (prev.trim() ? `${prev.trimEnd()} ${text}` : text));
          toast("متن صدا در جعبه نوشته شد");
          requestAnimationFrame(() => requestAnimationFrame(fitInput));
        } else {
          toast("متنی از صدا تشخیص داده نشد", "error");
        }
      } catch (e) {
        toast(e instanceof Error ? e.message : "خطا در تبدیل صدا", "error");
      } finally {
        recPhase.current = "idle";
        setTranscribing(false);
      }
    };
    if (rec.state !== "inactive") rec.stop();
  };

  const toggleRec = () => {
    if (recPhase.current === "transcribing") return;
    if (recPhase.current === "recording") stopRec();
    else void startRec();
  };

  const onKey = (e: React.KeyboardEvent) => {
    const phone = window.matchMedia("(max-width: 1023px)").matches;
    if (e.key === "Enter" && !e.shiftKey && !phone) {
      e.preventDefault();
      void send();
    }
  };

  const clearHistory = async () => {
    if (busy) return;
    try {
      await api.clearAgentHistory(currentBoardId);
      setMessages([]);
      toast("تاریخچه پاک شد");
    } catch (e) {
      toast(e instanceof Error ? e.message : "پاک نشد", "error");
    }
  };

  const autogrow = () => {
    const ta = taRef.current;
    if (!ta) return;
    ta.style.height = "auto";
    ta.style.height = `${Math.min(ta.scrollHeight, 120)}px`;
  };

  if (!agentOpen) return null;

  const confirmBtns = busy ? null : confirmFor(messages[messages.length - 1], Date.now());

  return (
    <aside className="agent glass" aria-label="دستیار هوشمند" role="region">
      <div className="agent-head">
        <span className={`agent-orb ${busy ? "thinking" : ""}`} aria-hidden="true">
          <span className="agent-orb-core" />
        </span>
        <div className="agent-title">
          <b>دستیار هوشمند</b>
          <span className="agent-status">
            <span className="agent-status-dot" aria-hidden="true" />
            {busy
              ? "در حال فکر کردن…"
              : `آنلاین · ${aiProvider === "openai" ? "اوپن‌ای" : "دیپ‌سیک"}`}
          </span>
        </div>
        <button type="button" className="agent-clear" onClick={() => void clearHistory()} disabled={busy}>
          پاک کردن تاریخچه
        </button>
        <button className="icon-btn agent-close" onClick={() => setAgentOpen(false)} aria-label="بستن دستیار">
          <Icon name="x" size={16} />
        </button>
      </div>

      <div className="agent-msgs" ref={listRef}>
        {messages.length === 0 && (
          <div className="agent-empty">
            <span className="agent-orb lg" aria-hidden="true">
              <span className="agent-orb-core" />
            </span>
            <h3>چه کمکی می‌توانم بکنم؟</h3>
            <p>به فارسی دستور بدهید؛ تسک بسازید، ورود و خروج ثبت کنید، مرخصی بخواهید یا تنظیمات را عوض کنید.</p>
            <div className="agent-suggests">
              {SUGGESTIONS.map((s) => (
                <button key={s} className="agent-suggest" onClick={() => void send(s)}>
                  <AgentMark size={14} />
                  {faNum(s)}
                </button>
              ))}
            </div>
          </div>
        )}
        {messages.map((m, i) => (
          <div
            key={i}
            className={`bubble ${m.role} ${m.streaming ? "streaming" : ""} ${m.error ? "error" : ""}`}
          >
            {m.role === "assistant" && (
              <span className="bubble-orb" aria-hidden="true" />
            )}
            <div className="bubble-body">
              {m.text ? (
                m.text.split("\n").map((line, j) => <p key={j}>{faNum(line) || " "}</p>)
              ) : (
                <span className="typing">
                  <i />
                  <i />
                  <i />
                </span>
              )}
              {m.streaming && m.text && <span className="cursor" />}
            </div>
          </div>
        ))}
        <div ref={endRef} className="agent-msgs-end" aria-hidden="true" />
      </div>

      <div className="agent-input">
        {recording && (
          <div className="rec-bar">
            <span className="rec-dot" />
            در حال ضبط… {faNum(recSeconds)} ثانیه — دوباره بزنید تا متوقف شود
          </div>
        )}
        {transcribing && (
          <div className="rec-bar rec-bar-wait">در حال تبدیل صدا به متن…</div>
        )}
        {confirmBtns && (
          <div className="agent-confirm" role="group" aria-label="تأیید یا لغو عملیات">
            <div className="agent-confirm-btns">
              {/* متن دقیق confirm_text / cancel_text سرور به‌عنوان پیام عادی کاربر فرستاده می‌شود */}
              <button
                type="button"
                className="btn btn-primary btn-sm"
                onClick={() => void send(confirmBtns.confirmText)}
              >
                {confirmBtns.confirmText}
              </button>
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                onClick={() => void send(confirmBtns.cancelText)}
              >
                {confirmBtns.cancelText}
              </button>
            </div>
          </div>
        )}
        <div className="agent-input-row">
          <textarea
            ref={taRef}
            className="agent-ta"
            placeholder="پیام یا دستور شما…"
            rows={1}
            value={input}
            onChange={(e) => {
              setInput(e.target.value);
              autogrow();
            }}
            onKeyDown={onKey}
          />
          <button
            type="button"
            className={`agent-mic ${recording ? "recording" : ""} ${transcribing ? "transcribing" : ""}`}
            title={recording ? "توقف ضبط" : "شروع ضبط صدا"}
            aria-label={recording ? "توقف ضبط" : "شروع ضبط صدا"}
            aria-pressed={recording}
            disabled={transcribing}
            onClick={toggleRec}
          >
            <Icon name={recording ? "stop" : "mic"} size={17} />
          </button>
          <button
            className="agent-send"
            onClick={() => void send()}
            disabled={!input.trim() || busy}
            aria-label="ارسال"
          >
            <Icon name="send" size={16} />
          </button>
        </div>
      </div>
    </aside>
  );
}
