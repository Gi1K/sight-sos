<script def>
{ "navigationBarTitleText": "도보 경로" }
</script>
<script setup>
import route from './route-data.js';
export default {
  data: { ...route, mapStyle: JSON.stringify({
    background: '#000000', land: '#020802', water: '#051405', building: '#0b260d',
    boundary: '#113913', road: '#1b5b20', labelPoint: '#123a15', lineWidth: 1, pointRadius: 1,
  }) },
};
</script>
<page>
  <view class="screen">
    <view class="header"><text class="title">{{name}}</text><text class="status">도보 {{distance}}m</text></view>
    <map class="map" tile-url="{{tiles}}" longitude="{{lng}}" latitude="{{lat}}" zoom="14" map-style="{{mapStyle}}">
      <template slot="overlays">
        <map-gpx data="{{gpx}}" stroke-color="#40ff5e" stroke-width="3" waypoint-color="#40ff5e" start-color="#40ff5e" end-color="#40ff5e" point-radius="3" label-visible="{{false}}"></map-gpx>
      </template>
    </map>
    <view class="footer">
      <text class="label">TMAP 경로 재생</text>
      <text class="source">OpenFreeMap · © OpenMapTiles · © OpenStreetMap</text>
    </view>
  </view>
</page>
<style>
  .screen { display: flex; flex-direction: column; height: 100%; width: 100%; background-color: #000000; box-sizing: border-box; padding: 8px 12px; gap: 6px; }
  .header, .footer { display: flex; flex-direction: row; align-items: center; justify-content: space-between; flex-shrink: 0; }
  .header { height: 30px; }
  .title { color: #40ff5e; font-size: 19px; line-height: 24px; }
  .status, .label { color: rgba(64,255,94,0.72); font-size: 13px; }
  .map { flex: 1; min-height: 0; width: 100%; }
  .source { color: rgba(64,255,94,0.72); font-size: 11px; }
</style>
