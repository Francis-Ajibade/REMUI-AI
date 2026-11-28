import { useEffect, useRef } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { REMOTE_CHOICE } from "./places";
import type { Coordinates } from "./places";

const ATLANTIC_CENTER: L.LatLngExpression = [45.6, -65.2];

const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

function pinIcon() {
  return L.divIcon({
    className: "map-pin-wrap",
    html: '<span class="map-pin"><span class="map-pin-dot"></span></span>',
    iconSize: [28, 36],
    iconAnchor: [14, 34],
  });
}

type Props = {
  locations: string[];
  coordinates: Record<string, Coordinates>;
  focus: string | null;
};

export default function LocationMap({ locations, coordinates, focus }: Props) {
  const containerRef = useRef<HTMLDivElement>(null);
  const mapRef = useRef<L.Map | null>(null);
  const markersRef = useRef<Map<string, L.Marker>>(new Map());

  useEffect(() => {
    if (!containerRef.current || mapRef.current) {
      return;
    }
    const map = L.map(containerRef.current, {
      center: ATLANTIC_CENTER,
      zoom: 6,
      zoomControl: false,
      attributionControl: true,
      scrollWheelZoom: false,
    });
    L.control.zoom({ position: "bottomright" }).addTo(map);
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
      maxZoom: 18,
    }).addTo(map);
    mapRef.current = map;
    const markers = markersRef.current;

    return () => {
      map.remove();
      mapRef.current = null;
      markers.clear();
    };
  }, []);

  useEffect(() => {
    const map = mapRef.current;
    if (!map) {
      return;
    }
    const markers = markersRef.current;
    const wanted = locations.filter((label) => coordinates[label]);

    for (const [label, marker] of markers) {
      if (!wanted.includes(label)) {
        marker.remove();
        markers.delete(label);
      }
    }
    for (const label of wanted) {
      if (!markers.has(label)) {
        const { lat, lon } = coordinates[label];
        const marker = L.marker([lat, lon], { icon: pinIcon(), keyboard: false })
          .bindTooltip(label, { direction: "top", offset: [0, -30], className: "map-label" })
          .addTo(map);
        markers.set(label, marker);
      }
    }

    const animate = !reduceMotion;
    if (focus === REMOTE_CHOICE) {
      return;
    }
    if (focus && coordinates[focus]) {
      const { lat, lon } = coordinates[focus];
      map.flyTo([lat, lon], 9, { animate, duration: 1.4 });
      markers.get(focus)?.openTooltip();
      return;
    }
    if (wanted.length > 1) {
      const bounds = L.latLngBounds(wanted.map((label) => [coordinates[label].lat, coordinates[label].lon]));
      map.flyToBounds(bounds, { animate, duration: 1.2, padding: [48, 48], maxZoom: 8 });
    } else if (wanted.length === 1) {
      const { lat, lon } = coordinates[wanted[0]];
      map.flyTo([lat, lon], 8, { animate, duration: 1.2 });
    }
  }, [locations, coordinates, focus]);

  return (
    <div className="map-frame">
      <div ref={containerRef} className="map-canvas" aria-label="Map of your chosen locations" />
      {locations.includes(REMOTE_CHOICE) && <span className="map-badge">Remote jobs from anywhere</span>}
    </div>
  );
}
