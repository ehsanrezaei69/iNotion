/** پوسته اصلی اپ — چیدمان مینیمال: نوار بالا + ریل آیکونی + محتوا */
import { useEffect } from "react";
import { useApp } from "./store";
import { AuthGate } from "./components/AuthGate";
import { TopBar } from "./components/TopBar";
import { Rail } from "./components/Rail";
import { Logo } from "./components/Logo";
import { HomeView } from "./components/HomeView";
import { BoardView } from "./components/BoardView";
import { ListView } from "./components/ListView";
import { CalendarView } from "./components/CalendarView";
import { AttendanceView } from "./components/AttendanceView";
import { AgentPanel } from "./components/AgentPanel";
import { TaskModal } from "./components/TaskModal";
import { NewBoardModal, SettingsModal, ShareBoardModal } from "./components/BoardModals";
import { CommandPalette } from "./components/CommandPalette";
import { QuickAddFab } from "./components/QuickAddFab";
import { BottomNav } from "./components/BottomNav";
import { Toasts } from "./components/Toasts";

function Shell() {
  const {
    view, setView, openNewTask, setPaletteOpen, closeTaskModal,
    taskModal, paletteOpen,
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
        case "0": setView("home"); break;
        case "1": setView("board"); break;
        case "2": setView("list"); break;
        case "3": setView("calendar"); break;
        case "4": setView("today"); break;
        case "5": setView("mine"); break;
        case "Escape":
          if (taskModal) closeTaskModal();
          else if (paletteOpen) setPaletteOpen(false);
          break;
      }
    };
    document.addEventListener("keydown", h);
    return () => document.removeEventListener("keydown", h);
  }, [openNewTask, setView, setPaletteOpen, closeTaskModal, taskModal, paletteOpen]);

  return (
    <div className="shell">
      <TopBar />
      <div className="shell-body">
        <Rail />
        <main className="content" id="content">
          {view === "home" && <HomeView />}
          {view === "board" && <BoardView />}
          {view === "attendance" && <AttendanceView />}
          {(view === "inbox" || view === "today" || view === "upcoming" || view === "list" || view === "mine") && (
            <ListView view={view} />
          )}
          {view === "calendar" && <CalendarView />}
          {/* دستیار همیشه مونت می‌ماند تا استریم هنگام جابه‌جایی قطع نشود */}
          <div className={`agent-host ${view === "agent" ? "on" : ""}`}>
            <AgentPanel />
          </div>
        </main>
      </div>
      <QuickAddFab />
      <BottomNav />
      <TaskModal />
      <NewBoardModal />
      <ShareBoardModal />
      <SettingsModal />
      <CommandPalette />
      <Toasts />
    </div>
  );
}

export default function App() {
  const { booted, loggedIn } = useApp();
  if (!booted) {
    return (
      <div className="boot">
        <Logo size={56} className="boot-logo" />
      </div>
    );
  }
  if (!loggedIn) {
    return (
      <>
        <AuthGate />
        <Toasts />
      </>
    );
  }
  return <Shell />;
}
