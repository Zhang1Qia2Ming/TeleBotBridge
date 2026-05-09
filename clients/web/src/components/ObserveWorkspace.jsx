import { useCallback, useEffect, useMemo, useState } from 'react';
import { useObserveSocket } from '../hooks/useObserveSocket';
import { HTTP_API_BASE, getWsUrl } from '../backendUrls';

const OBSERVE_HTTP_API = HTTP_API_BASE;
const OBSERVE_WS_URL = getWsUrl('/ws/observe');
const COLOR_PALETTE = ['#2563eb', '#dc2626', '#16a34a', '#7c3aed', '#ea580c', '#0891b2'];
const PLOT_DIMENSIONS = { width: 760, height: 320, padding: 32 };

function selectorKey(topic, field) {
  return `${topic}::${field}`;
}

function parseLivePayload(series, originNs) {
  const baseNs = BigInt(originNs || '0');
  return series.map((item) => ({
    key: selectorKey(item.topic, item.field),
    topic: item.topic,
    field: item.field,
    valueKind: item.value_kind,
    points: (item.points || []).map(([offsetMs, value]) => ({
      timeNs: baseNs + BigInt(Math.round(Number(offsetMs) * 1_000_000)),
      value: Number(value)
    }))
  }));
}

function mergeLiveSeries(previousMap, payloadSeries, originNs, windowSec, replaceAll) {
  const nextMap = replaceAll ? {} : { ...previousMap };
  const parsedSeries = parseLivePayload(payloadSeries, originNs);

  for (const series of parsedSeries) {
    const current = replaceAll ? [] : nextMap[series.key]?.points || [];
    const merged = replaceAll ? series.points : [...current, ...series.points];
    merged.sort((left, right) => (left.timeNs < right.timeNs ? -1 : left.timeNs > right.timeNs ? 1 : 0));

    const deduped = [];
    let lastTime = null;
    for (const point of merged) {
      if (lastTime !== null && point.timeNs === lastTime) {
        deduped[deduped.length - 1] = point;
      } else {
        deduped.push(point);
        lastTime = point.timeNs;
      }
    }

    const latest = deduped[deduped.length - 1]?.timeNs ?? 0n;
    const cutoff = latest - BigInt(windowSec) * 1_000_000_000n;
    nextMap[series.key] = {
      ...series,
      points: deduped.filter((point) => point.timeNs >= cutoff)
    };
  }

  return nextMap;
}

function convertLiveSeriesForPlot(seriesMap) {
  const seriesList = Object.values(seriesMap).filter((item) => item.points.length > 0);
  if (seriesList.length === 0) {
    return [];
  }

  const minTimeNs = seriesList.reduce((currentMin, series) => {
    const candidate = series.points[0]?.timeNs ?? currentMin;
    return candidate < currentMin ? candidate : currentMin;
  }, seriesList[0].points[0].timeNs);

  return seriesList.map((series) => ({
    key: series.key,
    label: `${series.topic} · ${series.field}`,
    topic: series.topic,
    field: series.field,
    points: series.points.map((point) => ({
      xMs: Number(point.timeNs - minTimeNs) / 1_000_000,
      value: point.value
    }))
  }));
}

function convertOfflineSeriesForPlot(payload) {
  return (payload?.series || []).map((series) => ({
    key: selectorKey(series.topic, series.field),
    label: `${series.topic} · ${series.field}`,
    topic: series.topic,
    field: series.field,
    points: (series.points || []).map(([xMs, value]) => ({ xMs: Number(xMs), value: Number(value) }))
  }));
}

function groupWatchByTopic(watchSelectors) {
  const grouped = new Map();
  for (const selector of watchSelectors) {
    if (!grouped.has(selector.topic)) {
      grouped.set(selector.topic, []);
    }
    grouped.get(selector.topic).push(selector.field);
  }
  return Array.from(grouped.entries()).map(([topic, fields]) => ({ topic, fields }));
}

function buildObserveWatchPayload(watchSelectors, selectedTopic) {
  const grouped = groupWatchByTopic(watchSelectors);
  if (!selectedTopic) {
    return grouped;
  }
  if (grouped.some((item) => item.topic === selectedTopic)) {
    return grouped;
  }
  return [...grouped, { topic: selectedTopic, fields: [] }];
}

function splitFieldPath(path) {
  const segments = [];
  const parts = String(path || '').split('.');
  for (const part of parts) {
    const matches = part.match(/([^[\]]+|\[\d*\])/g);
    if (matches) {
      segments.push(...matches);
    }
  }
  return segments;
}

function compareTreeLabels(left, right) {
  const isLeftIndex = /^\[\d+\]$/.test(left);
  const isRightIndex = /^\[\d+\]$/.test(right);
  if (isLeftIndex && isRightIndex) {
    return Number(left.slice(1, -1)) - Number(right.slice(1, -1));
  }
  if (isLeftIndex) {
    return 1;
  }
  if (isRightIndex) {
    return -1;
  }
  if (left.startsWith('__') && !right.startsWith('__')) {
    return 1;
  }
  if (!left.startsWith('__') && right.startsWith('__')) {
    return -1;
  }
  return left.localeCompare(right, 'zh-Hans-CN', { numeric: true });
}

function sortTreeNodes(nodes) {
  return [...nodes]
    .sort((left, right) => compareTreeLabels(left.label, right.label))
    .map((node) => ({
      ...node,
      children: sortTreeNodes(node.children || [])
    }));
}

function buildFieldTree(fields) {
  const roots = [];
  const rootMap = new Map();

  for (const field of fields) {
    const segments = splitFieldPath(field.path);
    if (segments.length === 0) {
      continue;
    }
    let currentList = roots;
    let currentMap = rootMap;
    let nodeId = '';

    segments.forEach((segment, index) => {
      nodeId = nodeId ? `${nodeId}/${segment}` : segment;
      let node = currentMap.get(segment);
      if (!node) {
        node = {
          id: nodeId,
          label: segment,
          children: [],
          childMap: new Map(),
          field: null
        };
        currentMap.set(segment, node);
        currentList.push(node);
      }
      if (index === segments.length - 1) {
        node.field = field;
      }
      currentList = node.children;
      currentMap = node.childMap;
    });
  }

  return sortTreeNodes(roots);
}

function createDefaultExpandedNodeMap(nodes) {
  return nodes.reduce((accumulator, node) => {
    accumulator[node.id] = true;
    return accumulator;
  }, {});
}

function findAncestorIdsForField(nodes, fieldPath, ancestors = []) {
  for (const node of nodes) {
    const nextAncestors = [...ancestors, node.id];
    if (node.field?.path === fieldPath) {
      return ancestors;
    }
    if (node.children?.length) {
      const result = findAncestorIdsForField(node.children, fieldPath, nextAncestors);
      if (result.length > 0) {
        return result;
      }
    }
  }
  return [];
}

function ObserveFieldTree({
  nodes,
  expandedNodes,
  onToggleNode,
  selectedTopic,
  watchedFieldKeys,
  onToggleWatchField
}) {
  if (!nodes.length) {
    return null;
  }

  return (
    <div className="observe-field-tree">
      {nodes.map((node) => (
        <ObserveFieldTreeNode
          key={node.id}
          node={node}
          depth={0}
          expandedNodes={expandedNodes}
          onToggleNode={onToggleNode}
          selectedTopic={selectedTopic}
          watchedFieldKeys={watchedFieldKeys}
          onToggleWatchField={onToggleWatchField}
        />
      ))}
    </div>
  );
}

function ObserveFieldTreeNode({
  node,
  depth,
  expandedNodes,
  onToggleNode,
  selectedTopic,
  watchedFieldKeys,
  onToggleWatchField
}) {
  const hasChildren = Array.isArray(node.children) && node.children.length > 0;
  const isExpanded = Boolean(expandedNodes[node.id]);
  const isLeaf = !hasChildren;
  const field = node.field;
  const isChartableLeaf = Boolean(isLeaf && field?.chartable);
  const isActive = Boolean(field && watchedFieldKeys.has(selectorKey(selectedTopic, field.path)));
  const rowClassName = [
    'observe-tree-row',
    hasChildren ? 'observe-tree-row-branch' : 'observe-tree-row-leaf',
    isActive ? 'observe-tree-row-active' : '',
    !isChartableLeaf && isLeaf ? 'observe-tree-row-disabled' : ''
  ]
    .filter(Boolean)
    .join(' ');
  const rowStyle = { paddingLeft: `${depth * 18 + 12}px` };
  const metaText = hasChildren
    ? `${node.children.length} 项`
    : field?.sample_required
      ? '等待样本'
      : field?.reason || field?.value_kind || '';

  if (hasChildren) {
    return (
      <div className="observe-tree-node">
        <button
          type="button"
          className={rowClassName}
          style={rowStyle}
          onClick={() => onToggleNode(node.id)}
        >
          <span className="observe-tree-main">
            <span className={`observe-tree-chevron ${isExpanded ? 'observe-tree-chevron-open' : ''}`}>▸</span>
            <span className="observe-tree-label">{node.label}</span>
          </span>
          <span className="observe-tree-meta">{metaText}</span>
        </button>
        {isExpanded &&
          node.children.map((childNode) => (
            <ObserveFieldTreeNode
              key={childNode.id}
              node={childNode}
              depth={depth + 1}
              expandedNodes={expandedNodes}
              onToggleNode={onToggleNode}
              selectedTopic={selectedTopic}
              watchedFieldKeys={watchedFieldKeys}
              onToggleWatchField={onToggleWatchField}
            />
          ))}
      </div>
    );
  }

  const content = (
    <>
      <span className="observe-tree-main">
        <span className="observe-tree-leaf-spacer" />
        <span className="observe-tree-label">{node.label}</span>
      </span>
      <span className="observe-tree-meta">{metaText}</span>
    </>
  );

  if (isChartableLeaf) {
    return (
      <button
        type="button"
        className={rowClassName}
        style={rowStyle}
        onClick={() => onToggleWatchField(selectedTopic, field.path)}
      >
        {content}
      </button>
    );
  }

  return (
    <div className={rowClassName} style={rowStyle}>
      {content}
    </div>
  );
}

function getDownloadUrl(path) {
  return `${OBSERVE_HTTP_API}${path}`;
}

function ObserveLinePlot({ series, title, emptyText }) {
  const plotData = useMemo(() => {
    if (!series || series.length === 0) {
      return null;
    }

    const allPoints = series.flatMap((item) => item.points);
    if (allPoints.length === 0) {
      return null;
    }

    const minX = Math.min(...allPoints.map((item) => item.xMs));
    const maxX = Math.max(...allPoints.map((item) => item.xMs));
    const minY = Math.min(...allPoints.map((item) => item.value));
    const maxY = Math.max(...allPoints.map((item) => item.value));
    const xSpan = maxX - minX || 1;
    const ySpan = maxY - minY || 1;

    const toPath = (points) =>
      points
        .map((point, index) => {
          const x =
            PLOT_DIMENSIONS.padding +
            ((point.xMs - minX) / xSpan) * (PLOT_DIMENSIONS.width - PLOT_DIMENSIONS.padding * 2);
          const y =
            PLOT_DIMENSIONS.height -
            PLOT_DIMENSIONS.padding -
            ((point.value - minY) / ySpan) * (PLOT_DIMENSIONS.height - PLOT_DIMENSIONS.padding * 2);
          return `${index === 0 ? 'M' : 'L'} ${x.toFixed(2)} ${y.toFixed(2)}`;
        })
        .join(' ');

    return {
      minX,
      maxX,
      minY,
      maxY,
      series: series.map((item, index) => ({
        ...item,
        color: COLOR_PALETTE[index % COLOR_PALETTE.length],
        path: toPath(item.points)
      }))
    };
  }, [series]);

  return (
    <div className="observe-plot">
      <div className="observe-plot-header">
        <h3 className="card-title">{title}</h3>
        {plotData && (
          <span className="channel-summary">
            X: {plotData.minX.toFixed(1)}ms ~ {plotData.maxX.toFixed(1)}ms
          </span>
        )}
      </div>
      {!plotData ? (
        <div className="observe-plot-empty">{emptyText}</div>
      ) : (
        <>
          <svg viewBox={`0 0 ${PLOT_DIMENSIONS.width} ${PLOT_DIMENSIONS.height}`} className="observe-plot-svg" role="img">
            <rect
              x={PLOT_DIMENSIONS.padding}
              y={PLOT_DIMENSIONS.padding}
              width={PLOT_DIMENSIONS.width - PLOT_DIMENSIONS.padding * 2}
              height={PLOT_DIMENSIONS.height - PLOT_DIMENSIONS.padding * 2}
              fill="#f8fafc"
              stroke="#e2e8f0"
              rx="10"
            />
            {plotData.series.map((item) => (
              <path
                key={item.key}
                d={item.path}
                fill="none"
                stroke={item.color}
                strokeWidth="2"
                strokeLinecap="round"
              />
            ))}
          </svg>
          <div className="observe-legend">
            {plotData.series.map((item) => (
              <span key={item.key} className="observe-legend-item">
                <span className="observe-legend-dot" style={{ backgroundColor: item.color }} />
                {item.label}
              </span>
            ))}
          </div>
        </>
      )}
    </div>
  );
}

export function ObserveWorkspace() {
  const [statusPayload, setStatusPayload] = useState(null);
  const [topics, setTopics] = useState([]);
  const [topicsStatus, setTopicsStatus] = useState('idle');
  const [topicsError, setTopicsError] = useState('');
  const [topicSearch, setTopicSearch] = useState('');
  const [selectedTopic, setSelectedTopic] = useState('');
  const [schema, setSchema] = useState([]);
  const [schemaStatus, setSchemaStatus] = useState('idle');
  const [expandedFieldNodes, setExpandedFieldNodes] = useState({});
  const [watchSelectors, setWatchSelectors] = useState([]);
  const [liveWindowSec, setLiveWindowSec] = useState(30);
  const [recordingTopics, setRecordingTopics] = useState({});
  const [recordingName, setRecordingName] = useState('observe-session');
  const [recordingNotes, setRecordingNotes] = useState('');
  const [recordings, setRecordings] = useState([]);
  const [selectedRecordingId, setSelectedRecordingId] = useState('');
  const [selectedRecording, setSelectedRecording] = useState(null);
  const [recordingFields, setRecordingFields] = useState([]);
  const [recordingQuery, setRecordingQuery] = useState({ startMs: 0, endMs: 60000 });
  const [offlineSeriesPayload, setOfflineSeriesPayload] = useState(null);
  const [viewMode, setViewMode] = useState('live');
  const [warnings, setWarnings] = useState([]);
  const [liveSeriesMap, setLiveSeriesMap] = useState({});
  const [actionError, setActionError] = useState('');

  const { status: socketStatus, lastObserveEvent, clearLastObserveEvent, sendMessage } = useObserveSocket(
    OBSERVE_WS_URL,
    true
  );

  const watchPayload = useMemo(
    () => buildObserveWatchPayload(watchSelectors, selectedTopic),
    [selectedTopic, watchSelectors]
  );

  const filteredTopics = useMemo(() => {
    const keyword = topicSearch.trim().toLowerCase();
    if (!keyword) {
      return topics;
    }
    return topics.filter((item) => {
      return item.name.toLowerCase().includes(keyword) || String(item.type || '').toLowerCase().includes(keyword);
    });
  }, [topicSearch, topics]);

  const livePlotSeries = useMemo(() => convertLiveSeriesForPlot(liveSeriesMap), [liveSeriesMap]);
  const offlinePlotSeries = useMemo(() => convertOfflineSeriesForPlot(offlineSeriesPayload), [offlineSeriesPayload]);
  const plotSeries = viewMode === 'recording' ? offlinePlotSeries : livePlotSeries;
  const fieldTree = useMemo(() => buildFieldTree(schema), [schema]);
  const selectedTopicWatchSelectors = useMemo(
    () => watchSelectors.filter((item) => item.topic === selectedTopic),
    [selectedTopic, watchSelectors]
  );
  const watchedFieldKeys = useMemo(
    () => new Set(selectedTopicWatchSelectors.map((item) => selectorKey(item.topic, item.field))),
    [selectedTopicWatchSelectors]
  );

  const loadStatus = useCallback(async () => {
    try {
      const response = await fetch(`${OBSERVE_HTTP_API}/api/observe/status`, { cache: 'no-store' });
      if (!response.ok) {
        throw new Error(`加载 observe 状态失败 (${response.status})`);
      }
      const payload = await response.json();
      setStatusPayload(payload);
    } catch (err) {
      setActionError(err.message);
    }
  }, []);

  const loadTopics = useCallback(async () => {
    setTopicsStatus('loading');
    setTopicsError('');
    try {
      const response = await fetch(`${OBSERVE_HTTP_API}/api/observe/topics`, { cache: 'no-store' });
      if (!response.ok) {
        throw new Error(`加载 topic 列表失败 (${response.status})`);
      }
      const payload = await response.json();
      setTopics(payload.topics || []);
      if (!selectedTopic && payload.topics?.length) {
        setSelectedTopic(payload.topics[0].name);
      }
      setTopicsStatus('loaded');
    } catch (err) {
      setTopicsStatus('error');
      setTopicsError(err.message);
    }
  }, [selectedTopic]);

  const loadSchema = useCallback(async (topicName) => {
    if (!topicName) {
      setSchema([]);
      return;
    }
    setSchemaStatus('loading');
    try {
      const response = await fetch(`${OBSERVE_HTTP_API}/api/observe/schema?topic=${encodeURIComponent(topicName)}`, {
        cache: 'no-store'
      });
      if (!response.ok) {
        throw new Error(`加载字段目录失败 (${response.status})`);
      }
      const payload = await response.json();
      setSchema(payload.fields || []);
      setSchemaStatus('loaded');
    } catch (err) {
      setSchemaStatus('error');
      setSchema([]);
      setActionError(err.message);
    }
  }, []);

  const loadRecordings = useCallback(async () => {
    try {
      const response = await fetch(`${OBSERVE_HTTP_API}/api/observe/recordings`, { cache: 'no-store' });
      if (!response.ok) {
        throw new Error(`加载录制列表失败 (${response.status})`);
      }
      const payload = await response.json();
      setRecordings(payload.recordings || []);
    } catch (err) {
      setActionError(err.message);
    }
  }, []);

  const openRecording = useCallback(async (recordingId) => {
    try {
      const [detailResponse, fieldsResponse] = await Promise.all([
        fetch(`${OBSERVE_HTTP_API}/api/observe/recordings/${recordingId}`, { cache: 'no-store' }),
        fetch(`${OBSERVE_HTTP_API}/api/observe/recordings/${recordingId}/fields`, { cache: 'no-store' })
      ]);
      if (!detailResponse.ok || !fieldsResponse.ok) {
        throw new Error('加载录制详情失败');
      }
      const detail = await detailResponse.json();
      const fieldsPayload = await fieldsResponse.json();
      setSelectedRecordingId(recordingId);
      setSelectedRecording(detail);
      setRecordingFields(fieldsPayload.fields || []);
      setRecordingQuery({
        startMs: 0,
        endMs: Math.max(1, Math.ceil(Number(detail.duration_ms || 0)))
      });
      setOfflineSeriesPayload(null);
      setViewMode('recording');
    } catch (err) {
      setActionError(err.message);
    }
  }, []);

  useEffect(() => {
    loadStatus();
    loadTopics();
    loadRecordings();
  }, [loadRecordings, loadStatus, loadTopics]);

  useEffect(() => {
    loadSchema(selectedTopic);
  }, [loadSchema, selectedTopic]);

  useEffect(() => {
    const nextExpandedNodes = createDefaultExpandedNodeMap(fieldTree);
    selectedTopicWatchSelectors.forEach((item) => {
      const ancestorIds = findAncestorIdsForField(fieldTree, item.field);
      ancestorIds.forEach((nodeId) => {
        nextExpandedNodes[nodeId] = true;
      });
    });
    setExpandedFieldNodes(nextExpandedNodes);
  }, [fieldTree, selectedTopicWatchSelectors]);

  useEffect(() => {
    if (socketStatus !== 'connected') {
      return;
    }
    sendMessage({
      type: 'observe_watch',
      window_sec: liveWindowSec,
      max_points_per_field: 1200,
      watch: watchPayload
    });
  }, [liveWindowSec, sendMessage, socketStatus, watchPayload]);

  useEffect(() => {
    if (!lastObserveEvent) {
      return;
    }

    if (lastObserveEvent.type === 'observe_hello') {
      setStatusPayload((current) => ({
        ...(current || {}),
        available: lastObserveEvent.available,
        reason: lastObserveEvent.reason,
        active_recording: lastObserveEvent.active_recording
      }));
      clearLastObserveEvent();
      return;
    }

    if (lastObserveEvent.type === 'observe_snapshot') {
      setLiveSeriesMap((current) => mergeLiveSeries(current, lastObserveEvent.series || [], lastObserveEvent.origin_ns, liveWindowSec, true));
      clearLastObserveEvent();
      return;
    }

    if (lastObserveEvent.type === 'observe_append') {
      setLiveSeriesMap((current) => mergeLiveSeries(current, lastObserveEvent.series || [], lastObserveEvent.origin_ns, liveWindowSec, false));
      clearLastObserveEvent();
      return;
    }

    if (lastObserveEvent.type === 'observe_topics_changed') {
      loadTopics();
      if (selectedTopic) {
        loadSchema(selectedTopic);
      }
      clearLastObserveEvent();
      return;
    }

    if (lastObserveEvent.type === 'observe_recording_state') {
      setStatusPayload((current) => ({
        ...(current || {}),
        active_recording: lastObserveEvent.active_recording
      }));
      loadRecordings();
      clearLastObserveEvent();
      return;
    }

    if (lastObserveEvent.type === 'observe_warning') {
      setWarnings((current) => [lastObserveEvent.warning, ...current].slice(0, 8));
      clearLastObserveEvent();
      return;
    }

    clearLastObserveEvent();
  }, [clearLastObserveEvent, lastObserveEvent, liveWindowSec, loadRecordings, loadSchema, loadTopics, selectedTopic]);

  const toggleWatchField = useCallback((topic, field) => {
    setWatchSelectors((current) => {
      const key = selectorKey(topic, field);
      const exists = current.some((item) => selectorKey(item.topic, item.field) === key);
      if (exists) {
        return current.filter((item) => selectorKey(item.topic, item.field) !== key);
      }
      return [...current, { topic, field }];
    });
    setViewMode('live');
  }, []);

  const toggleFieldNode = useCallback((nodeId) => {
    setExpandedFieldNodes((current) => ({
      ...current,
      [nodeId]: !current[nodeId]
    }));
  }, []);

  const toggleRecordingTopic = useCallback((topicName) => {
    setRecordingTopics((current) => ({
      ...current,
      [topicName]: !current[topicName]
    }));
  }, []);

  const selectedRecordingTopicNames = useMemo(() => {
    return Object.entries(recordingTopics)
      .filter(([, enabled]) => enabled)
      .map(([topic]) => topic);
  }, [recordingTopics]);

  const handleStartRecording = useCallback(async () => {
    setActionError('');
    try {
      const response = await fetch(`${OBSERVE_HTTP_API}/api/observe/recordings`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name: recordingName,
          notes: recordingNotes,
          topics: selectedRecordingTopicNames
        })
      });
      const payload = await response.json();
      if (!response.ok) {
        throw new Error(payload?.error?.message || '启动录制失败');
      }
      setStatusPayload((current) => ({ ...(current || {}), active_recording: payload }));
      loadRecordings();
    } catch (err) {
      setActionError(err.message);
    }
  }, [loadRecordings, recordingName, recordingNotes, selectedRecordingTopicNames]);

  const handleStopRecording = useCallback(async () => {
    const recordingId = statusPayload?.active_recording?.recording_id;
    if (!recordingId) {
      return;
    }
    setActionError('');
    try {
      const response = await fetch(`${OBSERVE_HTTP_API}/api/observe/recordings/${recordingId}/stop`, {
        method: 'POST'
      });
      const payload = await response.json();
      if (!response.ok) {
        throw new Error(payload?.error?.message || '停止录制失败');
      }
      setStatusPayload((current) => ({ ...(current || {}), active_recording: null }));
      loadRecordings();
      if (!selectedRecordingId) {
        setSelectedRecordingId(payload.recording_id);
      }
    } catch (err) {
      setActionError(err.message);
    }
  }, [loadRecordings, selectedRecordingId, statusPayload?.active_recording?.recording_id]);

  const loadRecordingPlot = useCallback(async () => {
    if (!selectedRecordingId) {
      return;
    }

    const availableKeys = new Set(recordingFields.map((item) => selectorKey(item.topic, item.field)));
    const selectors = watchSelectors
      .filter((item) => availableKeys.has(selectorKey(item.topic, item.field)))
      .map((item) => ({ topic: item.topic, field: item.field }));

    const effectiveSelectors =
      selectors.length > 0
        ? selectors
        : recordingFields.slice(0, 1).map((item) => ({ topic: item.topic, field: item.field }));

    if (effectiveSelectors.length === 0) {
      setActionError('当前录制没有可回看的字段');
      return;
    }

    try {
      const response = await fetch(`${OBSERVE_HTTP_API}/api/observe/recordings/${selectedRecordingId}/query`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          selectors: effectiveSelectors,
          start_ms: Number(recordingQuery.startMs || 0),
          end_ms: Number(recordingQuery.endMs || 0),
          max_points_per_series: 1500
        })
      });
      const payload = await response.json();
      if (!response.ok) {
        throw new Error(payload?.error?.message || '加载离线曲线失败');
      }
      setOfflineSeriesPayload(payload);
      setViewMode('recording');
    } catch (err) {
      setActionError(err.message);
    }
  }, [recordingFields, recordingQuery.endMs, recordingQuery.startMs, selectedRecordingId, watchSelectors]);

  const handleExportCsv = useCallback(async (recordingId) => {
    const effectiveSelectors = watchSelectors.map((item) => ({ topic: item.topic, field: item.field }));
    if (effectiveSelectors.length === 0 && recordingFields.length === 0) {
      setActionError('请先选择至少一个字段再导出');
      return;
    }

    try {
      const response = await fetch(`${OBSERVE_HTTP_API}/api/observe/recordings/${recordingId}/exports/csv`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          selectors: effectiveSelectors.length > 0 ? effectiveSelectors : [{ topic: recordingFields[0].topic, field: recordingFields[0].field }],
          start_ms: Number(recordingQuery.startMs || 0),
          end_ms: Number(recordingQuery.endMs || 0)
        })
      });
      const payload = await response.json();
      if (!response.ok) {
        throw new Error(payload?.error?.message || '导出 CSV 失败');
      }
      window.open(getDownloadUrl(`/api/observe/exports/${payload.export_id}/download`), '_blank', 'noopener,noreferrer');
      loadRecordings();
    } catch (err) {
      setActionError(err.message);
    }
  }, [loadRecordings, recordingFields, recordingQuery.endMs, recordingQuery.startMs, watchSelectors]);

  const handleDeleteRecording = useCallback(async (recordingId) => {
    if (!window.confirm('确认删除这条录制吗？')) {
      return;
    }
    try {
      const response = await fetch(`${OBSERVE_HTTP_API}/api/observe/recordings/${recordingId}`, {
        method: 'DELETE'
      });
      const payload = await response.json();
      if (!response.ok) {
        throw new Error(payload?.error?.message || '删除录制失败');
      }
      if (selectedRecordingId === recordingId) {
        setSelectedRecordingId('');
        setSelectedRecording(null);
        setRecordingFields([]);
        setOfflineSeriesPayload(null);
        setViewMode('live');
      }
      loadRecordings();
    } catch (err) {
      setActionError(err.message);
    }
  }, [loadRecordings, selectedRecordingId]);

  return (
    <div className="observe-layout">
      <div className="observe-column">
        <div className="card">
          <div className="observe-toolbar">
            <div>
              <h3 className="card-title">Observe 状态</h3>
              <p className="card-subtitle">
                WebSocket：{socketStatus} · 功能：{statusPayload?.available === false ? '不可用' : '可用'}
              </p>
            </div>
            <button type="button" className="btn-secondary" onClick={() => { loadStatus(); loadTopics(); loadRecordings(); }}>
              刷新
            </button>
          </div>
          {statusPayload?.reason && <div className="error-text">原因：{statusPayload.reason}</div>}
          {actionError && <div className="error-text">{actionError}</div>}
        </div>

        <div className="card">
          <div className="observe-toolbar">
            <div>
              <h3 className="card-title">Topic Explorer</h3>
            </div>
            <span className="channel-summary">{filteredTopics.length} 个 topic</span>
          </div>
          <div className="form-group">
            <label>搜索</label>
            <input value={topicSearch} onChange={(event) => setTopicSearch(event.target.value)} placeholder="/imu /joint..." />
          </div>
          {topicsStatus === 'error' ? (
            <div className="error-text">{topicsError}</div>
          ) : (
            <div className="observe-topic-list">
              {filteredTopics.map((topic) => (
                <button
                  key={topic.name}
                  type="button"
                  className={`observe-topic-item ${selectedTopic === topic.name ? 'observe-topic-item-active' : ''}`}
                  onClick={() => setSelectedTopic(topic.name)}
                >
                  <div>
                    <div className="observe-topic-name">{topic.name}</div>
                    <div className="observe-topic-meta">{topic.type}</div>
                  </div>
                  <label className="observe-checkbox">
                    <input
                      type="checkbox"
                      checked={Boolean(recordingTopics[topic.name])}
                      onChange={() => toggleRecordingTopic(topic.name)}
                    />
                    录制
                  </label>
                </button>
              ))}
              {filteredTopics.length === 0 && <div className="empty-text">没有匹配的 topic。</div>}
            </div>
          )}
        </div>

        <div className="card">
          <h3 className="card-title">Field Inspector</h3>
          <p className="card-subtitle">{selectedTopic || '请选择一个 topic'}</p>
          <div className="observe-field-list">
            {schemaStatus === 'loading' && <div className="empty-text">字段目录加载中...</div>}
            {schemaStatus !== 'loading' && fieldTree.length > 0 && (
              <ObserveFieldTree
                nodes={fieldTree}
                expandedNodes={expandedFieldNodes}
                onToggleNode={toggleFieldNode}
                selectedTopic={selectedTopic}
                watchedFieldKeys={watchedFieldKeys}
                onToggleWatchField={toggleWatchField}
              />
            )}
            {fieldTree.length === 0 && schemaStatus !== 'loading' && (
              <div className="empty-text">
                {schema.some((item) => item.sample_required)
                  ? '正在等待该 topic 的样本消息，字段会自动刷新。'
                  : '当前 topic 暂无可检查字段。'}
              </div>
            )}
          </div>
        </div>
      </div>

      <div className="observe-column observe-column-wide">
        <div className="card">
          <div className="observe-toolbar">
            <div>
              <h3 className="card-title">Plot Workspace</h3>
              <p className="card-subtitle">
                当前模式：{viewMode === 'recording' ? '离线回看' : '实时观测'} · 已选字段：{watchSelectors.length}
              </p>
            </div>
            <div className="observe-toolbar-actions">
              <select value={liveWindowSec} onChange={(event) => setLiveWindowSec(Number(event.target.value))}>
                {[5, 15, 30, 60].map((value) => (
                  <option key={value} value={value}>
                    {value}s 窗口
                  </option>
                ))}
              </select>
              <button type="button" className="btn-secondary" onClick={() => setViewMode('live')}>
                切回实时
              </button>
              {selectedRecordingId && (
                <button type="button" className="btn-secondary" onClick={loadRecordingPlot}>
                  加载回看
                </button>
              )}
            </div>
          </div>
          <ObserveLinePlot
            title={viewMode === 'recording' ? 'Recording Plot' : 'Live Plot'}
            series={plotSeries}
            emptyText={viewMode === 'recording' ? '选择录制并加载回看曲线。' : '勾选字段后会在这里显示实时曲线。'}
          />
        </div>

        <div className="card">
          <div className="observe-toolbar">
            <div>
              <h3 className="card-title">Watched Fields</h3>
            </div>
            <button type="button" className="btn-secondary" onClick={() => setWatchSelectors([])}>
              清空
            </button>
          </div>
          <div className="observe-pill-list">
            {watchSelectors.map((item) => (
              <button
                key={selectorKey(item.topic, item.field)}
                type="button"
                className="observe-pill"
                onClick={() => toggleWatchField(item.topic, item.field)}
              >
                {item.topic} · {item.field}
              </button>
            ))}
            {watchSelectors.length === 0 && <div className="empty-text">还没有添加实时字段。</div>}
          </div>
        </div>

        <div className="card">
          <h3 className="card-title">Warnings</h3>
          <div className="observe-warning-list">
            {warnings.map((warning, index) => (
              <div key={`${warning.code}-${index}`} className="result-block result-block-error">
                <div className="result-row">
                  <span className="result-label">{warning.code}</span>
                  <span className="channel-summary">{warning.topic || 'global'}</span>
                </div>
                <div className="result-detail">{warning.message}</div>
              </div>
            ))}
            {warnings.length === 0 && <div className="empty-text">暂无 observe warning。</div>}
          </div>
        </div>
      </div>

      <div className="observe-column">
        <div className="card">
          <h3 className="card-title">Recording Panel</h3>
          <div className="form-group">
            <label>录制名</label>
            <input value={recordingName} onChange={(event) => setRecordingName(event.target.value)} />
          </div>
          <div className="form-group">
            <label>备注</label>
            <input value={recordingNotes} onChange={(event) => setRecordingNotes(event.target.value)} />
          </div>
          <div className="result-detail">
            已选录制 topic：{selectedRecordingTopicNames.length > 0 ? selectedRecordingTopicNames.join(', ') : '无'}
          </div>
          <div className="action-row">
            <button
              type="button"
              className="btn-primary"
              disabled={selectedRecordingTopicNames.length === 0 || Boolean(statusPayload?.active_recording)}
              onClick={handleStartRecording}
            >
              开始录制
            </button>
            <button
              type="button"
              className="btn-secondary"
              disabled={!statusPayload?.active_recording}
              onClick={handleStopRecording}
            >
              停止录制
            </button>
          </div>
          <div className="result-detail">
            当前录制：{statusPayload?.active_recording ? statusPayload.active_recording.name : '无'}
          </div>
        </div>

        <div className="card">
          <h3 className="card-title">Recording Library</h3>
          <div className="observe-recording-list">
            {recordings.map((recording) => (
              <div key={recording.recording_id} className="observe-recording-item">
                <div>
                  <div className="observe-topic-name">{recording.name}</div>
                  <div className="observe-topic-meta">
                    {recording.status} · {Number(recording.duration_ms || 0).toFixed(1)}ms
                  </div>
                </div>
                <div className="observe-recording-actions">
                  <button type="button" className="btn-secondary" onClick={() => openRecording(recording.recording_id)}>
                    打开
                  </button>
                  <a
                    className="btn-secondary observe-link-button"
                    href={getDownloadUrl(`/api/observe/recordings/${recording.recording_id}/download/mcap`)}
                    target="_blank"
                    rel="noreferrer"
                  >
                    MCAP
                  </a>
                  <button type="button" className="btn-secondary" onClick={() => handleExportCsv(recording.recording_id)}>
                    CSV
                  </button>
                  <button type="button" className="btn-secondary" onClick={() => handleDeleteRecording(recording.recording_id)}>
                    删除
                  </button>
                </div>
              </div>
            ))}
            {recordings.length === 0 && <div className="empty-text">当前还没有录制文件。</div>}
          </div>
        </div>

        <div className="card">
          <h3 className="card-title">Offline Query</h3>
          <p className="card-subtitle">{selectedRecording ? selectedRecording.name : '请选择录制文件'}</p>
          <div className="form-row">
            <div className="form-group">
              <label>Start (ms)</label>
              <input
                type="number"
                value={recordingQuery.startMs}
                onChange={(event) => setRecordingQuery((current) => ({ ...current, startMs: event.target.value }))}
              />
            </div>
            <div className="form-group">
              <label>End (ms)</label>
              <input
                type="number"
                value={recordingQuery.endMs}
                onChange={(event) => setRecordingQuery((current) => ({ ...current, endMs: event.target.value }))}
              />
            </div>
          </div>
          <div className="observe-field-list">
            {recordingFields.map((field) => (
              <button
                key={selectorKey(field.topic, field.field)}
                type="button"
                className="observe-field-item"
                onClick={() => toggleWatchField(field.topic, field.field)}
              >
                <span>{field.topic} · {field.field}</span>
                <span className="observe-field-kind">{field.sample_count}</span>
              </button>
            ))}
            {recordingFields.length === 0 && <div className="empty-text">打开录制后会显示字段列表。</div>}
          </div>
        </div>
      </div>
    </div>
  );
}

export default ObserveWorkspace;
