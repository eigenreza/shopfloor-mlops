import { lazy, Suspense, useEffect } from "react";
import { Loading, REPO, setParams, useParam } from "./lib";
import { Overview } from "./pages/Overview";

const Health = lazy(() => import("./pages/Health").then((m) => ({ default: m.Health })));
const Inspection = lazy(() => import("./pages/Inspection").then((m) => ({ default: m.Inspection })));
const Energy = lazy(() => import("./pages/Energy").then((m) => ({ default: m.Energy })));
const Assistant = lazy(() => import("./pages/Assistant").then((m) => ({ default: m.Assistant })));
const Platform = lazy(() => import("./pages/Platform").then((m) => ({ default: m.Platform })));
const HowItWorks = lazy(() => import("./pages/Docs").then((m) => ({ default: m.HowItWorks })));
const DataAndApi = lazy(() => import("./pages/Docs").then((m) => ({ default: m.DataAndApi })));

const TABS = ["overview", "health", "inspection", "energy", "assistant", "platform", "how", "data"] as const;
type Tab = (typeof TABS)[number];
const NAV: { tab: Tab; label: string }[] = [
  { tab: "overview", label: "Overview" }, { tab: "health", label: "Machine health" },
  { tab: "inspection", label: "Inspection" }, { tab: "energy", label: "Energy" }, { tab: "assistant", label: "Assistant" }, { tab: "platform", label: "Platform" },
  { tab: "how", label: "About" },
];
const TITLES: Record<Tab, string> = { overview: "Overview", health: "Machine health", inspection: "Quality inspection", energy: "Energy plan",
  assistant: "Maintenance assistant", platform: "Platform", how: "About", data: "Data and API" };

function TabLink({ tab, current, children }: { tab: Tab; current: Tab; children: string }) {
  return (
    <a href={`?tab=${tab}`} aria-current={tab === current ? "page" : undefined}
      onClick={(e) => { e.preventDefault(); setParams({ tab }); scrollTo(0, 0); }}>{children}</a>
  );
}

export function App() {
  const [tab] = useParam<Tab>("tab", "overview", TABS);
  useEffect(() => { document.title = `${TITLES[tab]} · shopfloor-mlops`; }, [tab]);
  return (
    <>
      <a className="skip" href="#main">Skip to content</a>
      <header className="site">
        <div className="wrap">
          <a className="brand" href="?tab=overview" onClick={(e) => { e.preventDefault(); setParams({ tab: "overview" }); }}>shopfloor-mlops</a>
          <nav className="tabs" aria-label="Pages">
            {NAV.map((n) => <TabLink key={n.tab} tab={n.tab} current={tab}>{n.label}</TabLink>)}
          </nav>
          <a className="gh" href={REPO}>Source code on GitHub</a>
        </div>
      </header>
      <main id="main" className="wrap" tabIndex={-1}>
        {!["overview", "how", "data"].includes(tab) && <h1 className="page-title">{TITLES[tab]}</h1>}
        <Suspense fallback={<Loading />}>
          {tab === "overview" && <Overview />}
          {tab === "health" && <Health />}
          {tab === "inspection" && <Inspection />}
          {tab === "energy" && <Energy />}
          {tab === "assistant" && <Assistant />}
          {tab === "platform" && <Platform />}
          {tab === "how" && <HowItWorks />}
          {tab === "data" && <DataAndApi />}
        </Suspense>
      </main>
      <footer className="site">
        <div className="wrap">
          <p>Created by <strong>Reza Azad Gholami</strong> · <a href={REPO}>Source code on GitHub</a> · <TabLink tab="data" current={tab}>Data and API</TabLink> · <TabLink tab="how" current={tab}>About</TabLink></p>
          <p className="attr">Data: MetroPT-3 and MetroPT2 (Veloso, Ribeiro, Gama, Pereira and others; CC BY 4.0), VisA (Amazon Science; CC BY 4.0).</p>
        </div>
      </footer>
    </>
  );
}
