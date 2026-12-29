import "@fontsource-variable/instrument-sans";
import "@fontsource/big-shoulders-display/600";
import "@fontsource/big-shoulders-display/800";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Link, Navigate, Route, Routes, useParams } from "react-router-dom";
import Dashboard from "./pages/Dashboard.jsx";
import EventPage from "./pages/EventPage.jsx";
import OrderPage from "./pages/OrderPage.jsx";
import "./styles.css";

function Layout({ children }) {
  return (
    <>
      <header className="bar">
        <Link to="/" className="wordmark">SeatRush</Link>
      </header>
      <main>{children}</main>
    </>
  );
}

// Remount when the ID changes, so one page's state never shows for another.
function ById({ page: Page }) {
  const { id } = useParams();
  return <Page key={id} id={id} />;
}

createRoot(document.getElementById("root")).render(
  <BrowserRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
    <Layout>
      <Routes>
        <Route path="/" element={<Navigate to="/events/1" replace />} />
        <Route path="/events/:id" element={<ById page={EventPage} />} />
        <Route path="/orders/:id" element={<ById page={OrderPage} />} />
        <Route path="/dashboard" element={<Navigate to="/dashboard/1" replace />} />
        <Route path="/dashboard/:id" element={<ById page={Dashboard} />} />
        <Route path="*" element={<p className="notice">There is no page here. <Link to="/">Go to the sale</Link>.</p>} />
      </Routes>
    </Layout>
  </BrowserRouter>,
);
