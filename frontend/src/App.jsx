import { lazy, Suspense } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import Layout from "./components/Layout";
import { Spinner } from "./components/ui";
import { useAuth } from "./lib/auth";
import { RealtimeProvider } from "./lib/realtime";
import PasswordForm from "./components/PasswordForm";
import Login from "./pages/Login";

// Pages load on first visit, so the first screen downloads less.
const Alerts = lazy(() => import("./pages/Alerts"));
const CameraManagement = lazy(() => import("./pages/CameraManagement"));
const Dashboard = lazy(() => import("./pages/Dashboard"));
const LiveMonitoring = lazy(() => import("./pages/LiveMonitoring"));
const Occupancy = lazy(() => import("./pages/Occupancy"));
const Displays = lazy(() => import("./pages/Displays"));
const Gates = lazy(() => import("./pages/Gates"));
const Reports = lazy(() => import("./pages/Reports"));
const Settings = lazy(() => import("./pages/Settings"));
const Users = lazy(() => import("./pages/Users"));
const InOut = lazy(() => import("./pages/InOut"));
const VehicleHistory = lazy(() => import("./pages/VehicleHistory"));
// office parking (TypeScript)
const ParkLayout = lazy(() => import("./parking/ParkLayout"));
const FindParking = lazy(() => import("./parking/FindParking"));
const OfficeBooking = lazy(() => import("./parking/OfficeBooking"));
const MyBookings = lazy(() => import("./parking/MyBookings"));
const BookingDetail = lazy(() => import("./parking/MyBookings").then((m) => ({ default: m.BookingDetail })));
const MyVehicles = lazy(() => import("./parking/MyAccount").then((m) => ({ default: m.MyVehicles })));
const MyProfile = lazy(() => import("./parking/MyAccount").then((m) => ({ default: m.MyProfile })));
const Register = lazy(() => import("./parking/Register"));
const SecurityDesk = lazy(() => import("./parking/SecurityDesk"));
const BookingsAdmin = lazy(() => import("./parking/BookingsAdmin"));
const OfficesAdmin = lazy(() => import("./parking/OfficesAdmin"));

function Guard({ perm, children }) {
  const { can } = useAuth();
  if (!can(perm))
    return (
      <div className="bg-white border border-slate-200 rounded-xl p-10 text-center text-slate-500">
        You don&apos;t have permission to view this page.
      </div>
    );
  return children;
}

/** Shown instead of the app until the default password has been replaced (enforced by the server too). */
function FirstPasswordChange() {
  const { user, logout } = useAuth();
  return (
    <div className="min-h-screen flex items-center justify-center p-4 bg-slate-50">
      <div className="w-full max-w-md bg-white rounded-2xl shadow-sm border border-slate-200 p-6 sm:p-8 space-y-4">
        <div>
          <h1 className="text-xl font-bold text-navy-900">Set a new password</h1>
          <p className="text-sm text-slate-600 mt-1">
            <b>{user.username}</b> still uses the default password, which everyone can look up. Choose your own password to continue.
          </p>
        </div>
        <PasswordForm submitLabel="Save and continue" />
        <button type="button" onClick={() => logout()} className="text-sm text-slate-500 hover:text-slate-800 underline">Sign out</button>
      </div>
    </div>
  );
}

export default function App() {
  const { user, loading } = useAuth();
  if (loading) return <Spinner />;
  if (!user)
    return (
      <Suspense fallback={<Spinner />}>
        <Routes>
          <Route path="/register" element={<Register />} />
          <Route path="*" element={<Login />} />
        </Routes>
      </Suspense>
    );
  if (user.must_change_password) return <FirstPasswordChange />;
  const parkRoutes = (
    <Route path="park" element={<Guard perm="bookings.own"><ParkLayout /></Guard>}>
      <Route index element={<FindParking />} />
      <Route path="office/:id" element={<OfficeBooking />} />
      <Route path="bookings" element={<MyBookings />} />
      <Route path="bookings/:id" element={<BookingDetail />} />
      <Route path="vehicles" element={<MyVehicles />} />
      <Route path="profile" element={<MyProfile />} />
    </Route>
  );
  if (user.role === "EMPLOYEE")
    return (
      <RealtimeProvider enabled>
        <Suspense fallback={<Spinner />}>
          <Routes>
            {parkRoutes}
            <Route path="*" element={<Navigate to="/park" replace />} />
          </Routes>
        </Suspense>
      </RealtimeProvider>
    );
  return (
    <RealtimeProvider enabled={!!user}>
      <Routes>
        <Route path="/login" element={<Navigate to="/" replace />} />
        <Route path="/register" element={<Navigate to="/" replace />} />
        {parkRoutes}
        <Route element={<Layout />}>
          <Route index element={<Guard perm="dashboard.view"><Dashboard /></Guard>} />
          <Route path="live" element={<Guard perm="cameras.view"><LiveMonitoring /></Guard>} />
          <Route path="cameras" element={<Guard perm="cameras.view"><CameraManagement /></Guard>} />
          <Route path="entries" element={<Guard perm="vehicles.view"><InOut /></Guard>} />
          <Route path="exits" element={<Navigate to="/entries?tab=exit" replace />} />
          <Route path="history" element={<Guard perm="vehicles.view"><VehicleHistory /></Guard>} />
          <Route path="occupancy" element={<Guard perm="occupancy.view"><Occupancy /></Guard>} />
          <Route path="displays" element={<Guard perm="occupancy.view"><Displays /></Guard>} />
          <Route path="gates" element={<Guard perm="gates.open"><Gates /></Guard>} />
          <Route path="reports" element={<Guard perm="reports.view"><Reports /></Guard>} />
          <Route path="alerts" element={<Guard perm="alerts.view"><Alerts /></Guard>} />
          <Route path="users" element={<Guard perm="users.manage"><Users /></Guard>} />
          <Route path="settings" element={<Guard perm="settings.view"><Settings /></Guard>} />
          <Route path="security" element={<Guard perm="bookings.verify"><SecurityDesk /></Guard>} />
          <Route path="bookings" element={<Guard perm="bookings.verify"><BookingsAdmin /></Guard>} />
          <Route path="offices" element={<Guard perm="offices.manage"><OfficesAdmin /></Guard>} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </RealtimeProvider>
  );
}
