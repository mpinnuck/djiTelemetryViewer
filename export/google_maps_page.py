"""
google_maps_page.py  –  Builds a local web page showing the track on Google imagery.
"""

from typing import List

from model.telemetry_frame import TelemetryFrame


class GoogleMapsPage:

    def html(self, frames: List[TelemetryFrame]) -> str:
        fixes = [f for f in frames if f.has_fix]
        if not fixes:
            raise RuntimeError('This clip has no GPS positions to show.')
        coords = ','.join(f'[{f.latitude:.6f},{f.longitude:.6f}]' for f in fixes)
        return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>DJI Flight Path</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css"/>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<style>body{{margin:0}}#map{{height:100vh}}</style></head>
<body><div id="map"></div><script>
var coords=[{coords}];
var map=L.map('map');
L.tileLayer('https://{{s}}.google.com/vt/lyrs=s&x={{x}}&y={{y}}&z={{z}}',
  {{subdomains:['mt0','mt1','mt2','mt3'],maxZoom:20,attribution:'Google Satellite'}}).addTo(map);
var track=L.polyline(coords,{{color:'#f9e2af',weight:3,opacity:0.9}}).addTo(map);
map.fitBounds(track.getBounds(),{{maxZoom:18,padding:[30,30]}});
L.circleMarker(coords[0],{{radius:8,color:'#a6e3a1',fillColor:'#a6e3a1',fillOpacity:1}})
  .addTo(map).bindPopup('Start').openPopup();
L.circleMarker(coords[coords.length-1],{{radius:8,color:'#f38ba8',fillColor:'#f38ba8',fillOpacity:1}})
  .addTo(map).bindPopup('End');
</script></body></html>"""
