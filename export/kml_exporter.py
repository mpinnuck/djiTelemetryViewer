"""
kml_exporter.py  –  Writes the GPS track to KML for Google Earth.
"""

from typing import List
from xml.sax.saxutils import escape

from model.telemetry_frame import TelemetryFrame


class KmlExporter:

    def export(self, path: str, name: str, frames: List[TelemetryFrame]):
        fixes = [f for f in frames if f.has_fix]
        if not fixes:
            raise RuntimeError('This clip has no GPS positions to export.')
        coords = '\n'.join(f'        {f.longitude:.7f},{f.latitude:.7f},0' for f in fixes)
        points = ''.join(self._point(label, f) for label, f in
                         (('Start', fixes[0]), ('End', fixes[-1])))
        with open(path, 'w', encoding='utf-8') as file:
            file.write(f'''<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2">
<Document>
  <name>{escape(name)}</name>
  <Style id="track"><LineStyle><color>ff00aaff</color><width>4</width></LineStyle></Style>
  <Style id="Start"><IconStyle><color>ff00ff00</color><scale>1.2</scale></IconStyle></Style>
  <Style id="End"><IconStyle><color>ff0000ff</color><scale>1.2</scale></IconStyle></Style>
  <Placemark><name>Flight Path</name><styleUrl>#track</styleUrl>
    <LineString><tessellate>1</tessellate><altitudeMode>clampToGround</altitudeMode>
      <coordinates>
{coords}
      </coordinates></LineString></Placemark>
{points}</Document>
</kml>
''')

    @staticmethod
    def _point(label: str, f: TelemetryFrame) -> str:
        return (f'  <Placemark><name>{label}</name><styleUrl>#{label}</styleUrl>\n'
                f'    <Point><coordinates>{f.longitude:.7f},{f.latitude:.7f},0'
                f'</coordinates></Point></Placemark>\n')
