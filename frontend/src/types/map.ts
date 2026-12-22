export interface MapBounds {
  west: number;
  south: number;
  east: number;
  north: number;
}

export interface MapLayerInfo {
  id: string;
  name: string;
  file: string;
  geometry?: string;
  count?: number;
  description?: string;
  available?: boolean;
}

export interface MapManifest {
  version?: string;
  generated_at?: string;
  graph_version?: string;
  coordinate_system?: string;
  bounds?: MapBounds;
  layers?: MapLayerInfo[];
  attribution?: string[];
  coordinate_note?: string;
  no_api_key?: string;
  [key: string]: any;
}
