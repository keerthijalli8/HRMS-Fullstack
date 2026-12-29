
import React from "react";

import { ScoreRing } from "./ScoreRing.jsx";
import { Icon } from "./Icon.jsx";

import { apiClient } from "../../../api/index.js";
import { useLiveData } from "../../../hooks/useLiveData.js";


// ============================================================
// PERFORMANCE HEADER
// ============================================================

function PerformanceHeader({
  cycle,
  onViewFull
}) {

  return (
    <div className="
      flex flex-wrap items-center
      justify-between gap-2
      pb-1
    ">

      <div className="flex items-center gap-2.5">

        <div className="
          w-9 h-9 rounded-lg
          bg-accent/10 text-accent
          flex items-center justify-center
          shrink-0
        ">

          <Icon
            name="trending-up"
            className="w-[18px] h-[18px]"
          />

        </div>

        <div>

          <h3 className="
            font-display font-bold
            text-ink text-base leading-tight
          ">
            My Performance
          </h3>

          <p className="text-[11px] text-muted mt-0.5">
            Appraisal & Goals Summary
          </p>

        </div>

      </div>


      <div className="flex items-center gap-2">

        {cycle && (
          <span className="
            px-2.5 py-1 rounded-lg
            bg-accent/10 text-accent
            font-semibold text-[11px]
          ">
            {cycle}
          </span>
        )}

        {onViewFull && (

          <button
            type="button"
            onClick={onViewFull}
            className="
              min-h-[34px]
              px-3.5 py-1.5
              rounded-xl
              bg-surface2/75
              text-ink text-xs font-semibold
              flex items-center gap-1.5
              hover:bg-surface2
              hover:text-accent
              transition cursor-pointer
            "
          >

            View Full

            <Icon
              name="arrow-right"
              className="w-3.5 h-3.5"
            />

          </button>

        )}

      </div>

    </div>
  );
}


// ============================================================
// PERFORMANCE METRIC
// ============================================================

function PerformanceMetric({
  label,
  score
}) {

  const value = Number(score);

  const valid =
    score !== null &&
    score !== undefined &&
    Number.isFinite(value);

  const percentage =
    valid
      ? Math.min(100, Math.max(0, value))
      : 0;


  return (
    <div className="flex flex-col gap-1.5">

      <div className="
        flex items-center justify-between
        gap-2
      ">

        <span className="
          text-xs font-medium
          text-ink leading-snug
        ">
          {label}
        </span>

        <span className="
          text-xs font-bold
          font-num tabular-nums
          text-accent shrink-0
        ">
          {valid ? `${percentage}%` : "—"}
        </span>

      </div>

      <div
        className="
          w-full h-2 rounded-full
          bg-surface2
          border border-line/40
          overflow-hidden
        "
        role={valid ? "progressbar" : undefined}
        aria-label={label}
        aria-valuemin={valid ? 0 : undefined}
        aria-valuemax={valid ? 100 : undefined}
        aria-valuenow={valid ? percentage : undefined}
      >

        <div
          className="
            h-full rounded-full
            bg-accent
            transition-all duration-300
          "
          style={{
            width: `${percentage}%`
          }}
        />

      </div>

    </div>
  );
}


// ============================================================
// MY PERFORMANCE CARD
// ============================================================

const loadReviews = async () => {
  const [reviews, kpis] = await Promise.all([
    apiClient.get("/v1/performance"),
    apiClient.get("/v1/performance/kpis")
  ]);
  return { reviews: reviews.data || [], kpis: kpis.data || [] };
};

export const MyPerformanceCard = ({ currentUserId, onViewFull }) => {
  const { data } = useLiveData(loadReviews, ["performance"], { reviews: [], kpis: [] });

  const review = data.reviews
    .filter(row => row.employeeId === currentUserId)
    .sort((a, b) => String(b.createdAt).localeCompare(String(a.createdAt)))[0];

  const goals = (review?.goals || []).map(goal => ({
    key: goal.id || goal.title,
    label: goal.title,
    score: goal.progress
  }));
  const kpis = data.kpis
    .filter(row => row.employeeId === currentUserId)
    .map(row => ({ key: row.id, label: row.name, score: Math.round(row.progressPercentage) }));
  const metrics = [...kpis, ...goals].slice(0, 3);

  return (
    <section className="
      glass-card !p-5 sm:!p-6
      rounded-2xl
      flex flex-col gap-4
      w-full min-w-0
      text-left
    ">
      <PerformanceHeader cycle={review?.cycle} onViewFull={onViewFull} />

      {!review && !metrics.length ? (
        <p className="text-sm text-muted">You have no review, goals or KPIs yet.</p>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-12 gap-4 items-center">
          <div className="md:col-span-4 flex items-center gap-3.5 min-w-0 py-1">
            <ScoreRing score={review?.overallScore || null} size={92} />
            <div className="flex-1 min-w-0 flex flex-col gap-1.5">
              <h4 className="font-display font-bold text-ink text-sm leading-snug">
                {review?.rating || "Not rated"}
              </h4>
              <p className="text-xs text-muted">{review?.status || "Not started"}</p>
            </div>
          </div>
          <div className="md:col-span-8 min-w-0 md:pl-6 flex flex-col gap-2.5">
            <h4 className="uppercase tracking-wide text-[10.5px] font-semibold text-muted">
              Goals and KPIs
            </h4>
            {metrics.length
              ? metrics.map(metric => (
                <PerformanceMetric key={metric.key} label={metric.label} score={metric.score} />
              ))
              : <p className="text-xs text-muted">No goals or KPIs have been set.</p>}
          </div>
        </div>
      )}
    </section>
  );
};

export default MyPerformanceCard;
