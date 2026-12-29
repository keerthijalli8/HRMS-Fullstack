import React, { useEffect, useMemo, useState } from 'react';
import { Icon } from './Icon.jsx';
import {
  ALL_BENEFIT_ITEMS,
  getSavedBenefitsSelection,
  subscribeBenefits,
} from '../services/benefitsService.js';

export function RevealedBenefitsPanel({ currentUser }) {
  const companyId = currentUser?.companyId || 'NEX-IND';
  const [selectedKeys, setSelectedKeys] = useState(() =>
    getSavedBenefitsSelection(companyId)
  );
  const [expanded, setExpanded] = useState(false);

  useEffect(() => {
    setSelectedKeys(getSavedBenefitsSelection(companyId));
    return subscribeBenefits((nextKeys) => {
      if (Array.isArray(nextKeys)) {
        setSelectedKeys([...nextKeys]);
      } else {
        setSelectedKeys(getSavedBenefitsSelection(companyId));
      }
    });
  }, [companyId]);

  const activeItems = useMemo(() => {
    const keySet = new Set(selectedKeys || []);
    return ALL_BENEFIT_ITEMS.filter((item) => keySet.has(item.key));
  }, [selectedKeys]);

  if (!activeItems.length) return null;

  return (
    <section className="hr-surface-elevated rounded-2xl px-5 py-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3 min-w-0">
          <div className="w-9 h-9 rounded-xl hr-tint-accent flex items-center justify-center shrink-0">
            <Icon name="shield" className="w-4 h-4" />
          </div>
          <div className="min-w-0">
            <h3 className="text-sm font-semibold text-ink leading-tight">
              Active Benefits & Statutory Components
            </h3>
            <p className="text-xs text-muted mt-0.5">
              {activeItems.length} component{activeItems.length === 1 ? '' : 's'} enabled for {companyId}
            </p>
          </div>
        </div>

        <button
          type="button"
          onClick={() => setExpanded((prev) => !prev)}
          className="hr-surface-soft inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-medium text-ink hover:text-accent transition cursor-pointer"
        >
          <Icon name={expanded ? 'eye-off' : 'eye'} className="w-3.5 h-3.5" />
          {expanded ? 'Hide details' : 'Show details'}
        </button>
      </div>

      {expanded && (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-2.5 mt-4">
          {activeItems.map((item) => (
            <div
              key={item.key}
              className="hr-surface-soft rounded-xl px-3.5 py-2.5 flex items-start justify-between gap-2"
            >
              <div className="min-w-0">
                <p className="text-xs font-semibold text-ink truncate">
                  {item.name}
                </p>
                <p className="text-[11px] text-muted mt-0.5 truncate">
                  {item.calcType} · {item.frequency}
                </p>
              </div>
              <span className="hr-tint-accent px-2 py-0.5 rounded-full text-[10px] font-semibold whitespace-nowrap shrink-0">
                {item.category}
              </span>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

export default RevealedBenefitsPanel;
