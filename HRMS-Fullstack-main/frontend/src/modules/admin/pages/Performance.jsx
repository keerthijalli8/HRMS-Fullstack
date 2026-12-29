import { useAuth } from "../../../auth/AuthContext.jsx";
import TeamPerformance from "../../../shared/TeamPerformance.jsx";
import { PageHeader } from "../components/ModulePrimitives";
import "../style/Modules.css";

export default function Performance() {
  const { user } = useAuth();
  return (
    <div className="module-page">
      <PageHeader title="Performance" description="Reviews, goals, KPIs and feedback for the whole company." />
      <TeamPerformance currentUserId={user?.employeeId} />
    </div>
  );
}
