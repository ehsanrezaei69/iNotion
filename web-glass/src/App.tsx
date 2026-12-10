/** پوسته اصلی اپ — چیدمان، میان‌برها، پس‌زمینه شفاف */
import { useEffect } from "react";
import { useApp } from "./store";
import { AuthGate } from "./components/AuthGate";
import { Sidebar } from "./components/Sidebar";
import { Header } from "./components/Header";
import { FilterBar } from "./components/FilterBar";
import { BoardView } from "./components/BoardView";
import { ListView } from "./components/ListView";
import { CalendarView } from "./components/CalendarView";
import { AttendanceView } from "./components/AttendanceView";
import { AgentPanel } from "./components/AgentPanel";
import { TaskModal } from "./components/TaskModal";
import { NewBoardModal, SettingsModal, ShareBoardModal } from "./components/BoardModals";
import { CommandPalette } from "./components/CommandPalette";
import { QuickAddFab } from "./components/QuickAddFab";
import { BottomNav, MobileBoardSheet } from "./components/BottomNav";
import { Toasts } from "./components/Toasts";
import { BootError, NetBanner } from "./components/NetBanner";

function Aurora() {
  const { bg } = useApp();
  const custom = bg && bg !== "default";
  return (
    <div className={`aurora ${custom ? "aurora-photo" : ""}`} aria-hidden="true">
      {custom ? (
        <div
          className="aurora-img"
          style={{ backgroundImage: `url(${import.meta.env.BASE_URL}bg/${bg}.jpg)` }}
        />
      ) : (
        <>
          <div className="aurora-mesh" />
          <span className="orb orb-1" />
          <span className="orb orb-2" />
          <span className="orb orb-3" />
          <span className="orb orb-4" />
          <div className="aurora-noise" />
        </>
      )}
    </div>
  );
}

function Shell() {
  const {
    view, setView, openNewTask, setPaletteOpen, closeTaskModal, setAgentOpen,
    taskModal, paletteOpen, agentOpen,
  } = useApp();

  /* میان‌برهای صفحه‌کلید */
  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      const tag = (document.activeElement?.tagName || "").toLowerCase();
      const inInput = tag === "input" || tag === "textarea" || tag === "select";
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen(true);
        return;
      }
      if (inInput) return;
      switch (e.key) {
        case "c": case "C": openNewTask(); break;
        case "f": case "F": setPaletteOpen(true); break;
        case "1": setView("board"); break;
        case "2": setView("list"); break;
        case "3": setView("calendar"); break;
        case "4": setView("today"); break;
        case "5": setView("mine"); break;
        case "Escape":
          if (taskModal) closeTaskModal();
          else if (paletteOpen) setPaletteOpen(false);
          else setAgentOpen(false);
          break;
      }
    };
    document.addEventListener("keydown", h);
    return () => document.removeEventListener("keydown", h);
  }, [openNewTask, setView, setPaletteOpen, closeTaskModal, setAgentOpen, taskModal, paletteOpen]);

  return (
    <div className={`shell ${agentOpen ? "agent-open" : ""}`}>
      <Aurora />
      <Sidebar />
      <div className="main-col">
        <Header />
        <FilterBar />
        <main className="content" id="content">
          {view === "board" && <BoardView />}
          {view === "attendance" && <AttendanceView />}
          {(view === "inbox" || view === "today" || view === "upcoming" || view === "list" || view === "mine") && (
            <ListView view={view} />
          )}
          {view === "calendar" && <CalendarView />}
        </main>
      </div>
      <AgentPanel />
      <QuickAddFab />
      <BottomNav />
      <MobileBoardSheet />
      <TaskModal />
      <NewBoardModal />
      <ShareBoardModal />
      <SettingsModal />
      <CommandPalette />
      <Toasts />
      {/* دکمه شناور دستیار در موبایل وقتی بسته است */}
      <AgentFab />
      <NetBanner />
    </div>
  );
}

function AgentFab() {
  const { agentOpen, setAgentOpen } = useApp();
  if (agentOpen) return null;
  return (
    <button className="agent-fab" onClick={() => setAgentOpen(true)} aria-label="باز کردن دستیار هوشمند">
      <span className="agent-orb sm" aria-hidden="true">
        <span className="agent-orb-core" />
      </span>
    </button>
  );
}

export default function App() {
  const { booted, loggedIn, bootError } = useApp();
  if (!booted) {
    return (
      <div className="boot">
        <Aurora />
        <span className="agent-orb lg" aria-hidden="true">
          <span className="agent-orb-core" />
        </span>
      </div>
    );
  }
  if (!loggedIn) {
    return (
      <>
        <Aurora />
        {bootError ? <BootError /> : <AuthGate />}
        <Toasts />
        <NetBanner />
      </>
    );
  }
  return <Shell />;
}
