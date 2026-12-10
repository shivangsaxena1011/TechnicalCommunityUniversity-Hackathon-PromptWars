import { useEffect, useRef } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import type { ProposalItem, TwinFacility, TwinRoute } from "../../types/medisight";

interface Props {
  facilities: TwinFacility[];
  routes: TwinRoute[];
  activeTransfers: ProposalItem[];
}

function escapeHtml(val: unknown): string {
  return String(val ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export function DigitalTwinMap({ facilities, routes, activeTransfers }: Props) {
  const containerRef = useRef<HTMLDivElement>(null);
  const mapRef = useRef<L.Map | null>(null);

  useEffect(() => {
    return () => {
      if (mapRef.current) {
        mapRef.current.remove();
        mapRef.current = null;
      }
    };
  }, []);

  useEffect(() => {
    if (!containerRef.current) return;
    if (!mapRef.current) {
      mapRef.current = L.map(containerRef.current, {
        center: [18.95, 73.25],
        zoom: 9,
        zoomControl: true,
      });
      L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
        attribution: "&copy; OpenStreetMap contributors",
      }).addTo(mapRef.current);
    }
    const map = mapRef.current;

    // Clear existing non-tile layers
    map.eachLayer((layer) => {
      if (!(layer instanceof L.TileLayer)) {
        map.removeLayer(layer);
      }
    });

    const facMap = new Map<string, TwinFacility>();
    facilities.forEach((f) => facMap.set(f.id, f));

    // Draw base routes
    routes.forEach((r) => {
      const o = facMap.get(r.origin_facility_id);
      const d = facMap.get(r.destination_facility_id);
      if (!o || !d) return;
      L.polyline(
        [
          [o.latitude, o.longitude],
          [d.latitude, d.longitude],
        ],
        {
          color: r.is_available ? "#94a3b8" : "#ef4444",
          weight: r.is_available ? 1.5 : 2,
          dashArray: r.is_available ? "4 6" : "2 4",
          opacity: 0.65,
        }
      ).addTo(map);
    });

    // Draw active transfer arcs
    activeTransfers.forEach((t) => {
      const o = facMap.get(t.donor_facility_id);
      const d = facMap.get(t.recipient_facility_id);
      if (!o || !d) return;
      const color = t.status === "IN_TRANSIT" ? "#059669" : t.status === "APPROVED" ? "#0284c7" : "#2563eb";
      L.polyline(
        [
          [o.latitude, o.longitude],
          [d.latitude, d.longitude],
        ],
        { color, weight: 4, opacity: 0.9 }
      )
        .bindTooltip(`${t.donor_facility_id} → ${t.recipient_facility_id}: ${t.proposed_quanta} units (${t.status})`)
        .addTo(map);
    });

    // Draw facility nodes
    facilities.forEach((f) => {
      const color =
        f.status_badge === "OFFLINE"
          ? "#64748b"
          : f.status_badge === "CRITICAL"
          ? "#dc2626"
          : f.status_badge === "WARNING"
          ? "#d97706"
          : "#059669";

      L.circleMarker([f.latitude, f.longitude], {
        radius: 11,
        fillColor: color,
        color: "#ffffff",
        weight: 2.5,
        fillOpacity: 0.95,
      })
        .bindPopup(
          `<div style="font-size:12px;line-height:1.4">
            <strong>${escapeHtml(f.name)}</strong><br/>
            Type: ${escapeHtml(f.facility_type)}<br/>
            Status: <b>${escapeHtml(f.status_badge)}</b> (Risk ${escapeHtml(f.max_risk_score)})<br/>
            On-Hand Stock: ${escapeHtml(f.total_stock_quanta)} units
          </div>`
        )
        .addTo(map);
    });
  }, [facilities, routes, activeTransfers]);

  return (
    <div
      ref={containerRef}
      role="region"
      aria-label="Healthcare supply chain network map"
      className="h-[300px] sm:h-[420px] w-full rounded-lg border border-slate-200 dark:border-slate-800"
    />
  );
}
