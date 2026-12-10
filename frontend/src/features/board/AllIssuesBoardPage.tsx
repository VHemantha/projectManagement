import { Columns3, Plus, Settings } from 'lucide-react'
import { useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'

import styles from './AllIssuesBoardPage.module.css'
import { BoardColumnsDialog } from './BoardColumnsDialog'
import { useCrossProjectBoard } from './crossProjectBoard'
import { defaultsFromColumn } from './createFromBoard'
import { KanbanBoard } from './KanbanBoard'
import { TasksSummary } from './TasksSummary'
import { useClients } from '@/api/clients'
import { useAllIssues, useMoveIssue } from '@/api/issues'
import { useTeam, useTeams } from '@/api/teams'
import { Button, Tabs, TabsList, TabsTrigger } from '@/design-system'
import { CreateClientDialog } from '@/features/projects/CreateClientDialog'
import { type GroupByOption, IssueTable } from '@/features/tables/IssueTable'
import { TeamGoalsTab } from '@/features/teams/TeamGoalsTab'
import { TeamMembersTab } from '@/features/teams/TeamMembersTab'
import { TeamSubWorkspacesTab } from '@/features/teams/TeamSubWorkspacesTab'
import { useUiStore } from '@/store/uiStore'

const NONE = 'none'
const VIEWS = [
  { id: 'kanban', label: 'Kanban' },
  { id: 'tasks', label: 'Tasks' },
  { id: 'summary', label: 'Summary' },
] as const
// A workspace's own tabs, from its page in the old Workspaces section (now hidden from the menu,
// AFIT, 20 Nov 2026): shown while one workspace is picked.
const WORKSPACE_VIEWS = [
  { id: 'sub-workspaces', label: 'Sub-workspaces' },
  { id: 'goals', label: 'Goals' },
  { id: 'members', label: 'Members' },
] as const
type View = (typeof VIEWS)[number]['id'] | (typeof WORKSPACE_VIEWS)[number]['id']
const SETTINGS = 'settings' // a tab that opens the sub-workspace's settings, not a view

/** The tasks of the Projects section — on a Kanban, as a task list, or as a summary report —
 * narrowed by Workspace and Sub-workspace. The Projects tree opens it filtered to the row clicked
 * (a workspace, or a sub-workspace within its workspace).
 *
 * Cross-project board in the Projects section: every project's tasks, narrowed by Workspace
 * (a workspace's own + contributing projects; a top-level workspace also covers the workspaces
 * inside it) and by Sub-workspace. Cards and columns follow each project's own board settings (see
 * useCrossProjectBoard). The filters live in the URL (using the /api/issues/ filter
 * names), so a filtered view can be bookmarked or shared and the Projects tree's client leaves
 * can link straight to it. */
export function AllIssuesBoardPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const teamId = searchParams.get('team') ?? ''
  const clientId = searchParams.get('client') ?? ''
  const noTeam = searchParams.get('no_team') === 'true'
  const noClient = searchParams.get('no_client') === 'true'
  // Archived tasks are hidden unless asked for (AFIT, 10 Dec 2026): on the task list only; the board and summary never show them.
  const showArchived = searchParams.get('archived') === 'include'
  const openCreateIssue = useUiStore((s) => s.openCreateIssue)
  // The board's filters are what it knows about a new task: its workspace and sub-workspace.
  const filterDefaults = {
    ...(teamId && !noTeam ? { teamId: Number(teamId) } : {}),
    ...(clientId && !noClient ? { clientId: Number(clientId) } : {}),
  }
  // Set by the tree's Team mode: that team's own projects only, not its sub-teams'.
  const excludeSubTeams = searchParams.get('exclude_sub_teams') === 'true'
  const { data: teams } = useTeams()
  const { data: clients } = useClients()
  const moveIssue = useMoveIssue()
  const [clientSettingsOpen, setClientSettingsOpen] = useState(false)
  const [columnsOpen, setColumnsOpen] = useState(false)
  const [groupBy, setGroupBy] = useState<GroupByOption>('project')
  const selectedClient = clientId ? clients?.find((c) => String(c.id) === clientId) : undefined
  const selectedTeam = teamId ? teams?.find((t) => String(t.id) === teamId) : undefined
  // One workspace picked: its own tabs (sub-workspaces, goals, members) join the views.
  const workspaceId = teamId && !noTeam ? teamId : undefined
  const { data: workspace } = useTeam(workspaceId)
  const views = workspaceId ? [...VIEWS, ...WORKSPACE_VIEWS] : VIEWS
  const view: View = (views.find((v) => v.id === searchParams.get('view'))?.id ?? 'kanban') as View
  const setView = (next: string) => {
    const params = new URLSearchParams(searchParams)
    if (next === 'kanban') params.delete('view')
    else params.set('view', next)
    setSearchParams(params, { replace: true })
  }
  // "Team 4 › RWCA": what the page is showing, from the filters.
  const heading = [noTeam ? 'No workspace' : selectedTeam?.name, noClient ? 'No sub-workspace' : selectedClient?.name].filter(Boolean).join(' › ')

  // value: '' (any), NONE, or an id. Picking from a dropdown replaces everything the tree may
  // have set for that dimension, including exclude_sub_teams.
  const setFilter = (name: 'team' | 'client', value: string) => {
    const next = new URLSearchParams(searchParams)
    next.delete(name)
    next.delete(`no_${name}`)
    if (name === 'team') next.delete('exclude_sub_teams')
    if (value === NONE) next.set(`no_${name}`, 'true')
    else if (value) next.set(name, value)
    setSearchParams(next, { replace: true })
  }

  // Every task (not the first few hundred): the task list pages through them.
  const { data: issuesPage, isLoading } = useAllIssues({
    ...(noTeam ? { no_team: true } : teamId ? { team: Number(teamId), exclude_sub_teams: excludeSubTeams || undefined } : {}),
    ...(noClient ? { no_client: true } : clientId ? { client: Number(clientId) } : {}),
    no_parent: true,
    exclude_type: 'Epic',
    ordering: 'rank',
    ...(showArchived && view === 'tasks' ? { include_archived: true } : {}),
  })
  const issues = useMemo(() => issuesPage?.results ?? [], [issuesPage])
  const total = issuesPage?.count ?? 0

  const board = useCrossProjectBoard(issues)
  const canChangeColumns = board.projectKeys.some((k) => board.boards[k]?.can_configure)
  const projectNames = useMemo(() => Object.fromEntries(issues.map((i) => [i.project_key, i.project_name])), [issues])

  // Groups first, each followed by its sub-teams, so the dropdown reads like the tree.
  const teamOptions = useMemo(() => {
    const all = teams ?? []
    const groups = all.filter((t) => !t.parent)
    const ordered = groups.flatMap((g) => [
      { team: g, depth: 0 },
      ...all.filter((t) => t.parent?.id === g.id).map((t) => ({ team: t, depth: 1 })),
    ])
    const placed = new Set(ordered.map((o) => o.team.id))
    return [...ordered, ...all.filter((t) => !placed.has(t.id)).map((t) => ({ team: t, depth: 1 }))]
  }, [teams])

  const teamValue = noTeam ? NONE : teamId
  const clientValue = noClient ? NONE : clientId
  const filtersActive = !!teamValue || !!clientValue
  const selectedHasSubTeams = !!teamId && (teams ?? []).some((t) => String(t.parent?.id) === teamId)

  return (
    <div className={styles.page}>
      <div className={styles.header}>
        <h1 className={styles.title}>{heading || 'All tasks'}</h1>
        {/* Settings sits next to Summary (AFIT, 13 Nov 2026): it opens the sub-workspace's settings
            in a window, so the view behind it stays as it was. */}
        <Tabs value={view} onValueChange={(next) => (next === SETTINGS ? setClientSettingsOpen(true) : setView(next))}>
          <TabsList aria-label="Views">
            {views.map((v) => (
              <TabsTrigger key={v.id} value={v.id}>
                {v.label}
              </TabsTrigger>
            ))}
            {selectedClient && (
              <TabsTrigger value={SETTINGS}>
                <Settings size={13} style={{ verticalAlign: '-2px', marginRight: 4 }} aria-hidden="true" />
                Settings
              </TabsTrigger>
            )}
          </TabsList>
        </Tabs>
        <div className={styles.filters}>
          <label className={styles.filter}>
            <span className={styles.filterLabel}>Workspace</span>
            <select
              className={styles.select}
              value={teamValue}
              onChange={(e) => setFilter('team', e.target.value)}
              aria-label="Filter by workspace"
            >
              <option value="">Any workspace</option>
              <option value={NONE}>No workspace</option>
              {teamOptions.map(({ team, depth }) => (
                <option key={team.id} value={team.id}>
                  {depth ? `   ${team.name}` : team.name}
                </option>
              ))}
            </select>
          </label>
          <label className={styles.filter}>
            <span className={styles.filterLabel}>Sub-workspace</span>
            <select
              className={styles.select}
              value={clientValue}
              onChange={(e) => setFilter('client', e.target.value)}
              aria-label="Filter by sub-workspace"
            >
              <option value="">Any sub-workspace</option>
              <option value={NONE}>No sub-workspace (internal)</option>
              {clients?.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          </label>
          {filtersActive && (
            <button type="button" className={styles.clear} onClick={() => setSearchParams(view === 'kanban' ? {} : { view }, { replace: true })}>
              Clear filters
            </button>
          )}
          {view === 'tasks' && (
            <label className={styles.archivedToggle}>
              <input
                type="checkbox"
                checked={showArchived}
                onChange={(e) => {
                  const next = new URLSearchParams(searchParams)
                  if (e.target.checked) next.set('archived', 'include')
                  else next.delete('archived')
                  setSearchParams(next, { replace: true })
                }}
              />
              Show archived
            </label>
          )}
          {!isLoading && (
            <span className={styles.count}>
              {total > issues.length
                ? `Showing ${issues.length} of ${total} tasks`
                : `${total} task${total === 1 ? '' : 's'}`}
              {excludeSubTeams && selectedHasSubTeams && ' · excluding workspaces inside it'}
            </span>
          )}
        </div>
      </div>
      <BoardColumnsDialog
        open={columnsOpen}
        onOpenChange={setColumnsOpen}
        projectKeys={board.projectKeys}
        boards={board.boards}
        projectNames={projectNames}
        columnNames={board.columns.map((c) => c.name)}
      />
      <CreateClientDialog open={clientSettingsOpen} onOpenChange={setClientSettingsOpen} client={selectedClient} />
      {view === 'tasks' && (
        <div className={styles.panel}>
          <IssueTable
            tableId="all-tasks"
            selectable
            issues={issues}
            isLoading={isLoading}
            groupBy={groupBy}
            onGroupByChange={setGroupBy}
            availableGroupBy={['none', 'project', 'status', 'assignee']}
            showProjectColumn
            emptyMessage={filtersActive ? 'No tasks match this workspace/sub-workspace.' : 'No tasks yet.'}
          />
        </div>
      )}
      {view === 'sub-workspaces' && workspace && (
        <div className={styles.panel}>
          <TeamSubWorkspacesTab team={workspace} />
        </div>
      )}
      {view === 'goals' && workspace && (
        <div className={styles.panel}>
          <TeamGoalsTab team={workspace} />
        </div>
      )}
      {view === 'members' && workspace && (
        <div className={styles.panel}>
          <TeamMembersTab team={workspace} />
        </div>
      )}
      {view === 'summary' && (
        <div className={styles.panel}>
          <TasksSummary issues={issues} isLoading={isLoading} />
        </div>
      )}
      <div className={styles.board} hidden={view !== 'kanban'}>
        <KanbanBoard
          issues={issues}
          columns={board.columns}
          cardConfigByProject={board.cardConfigByProject}
          isLoading={isLoading || board.isLoading}
          emptyMessage={filtersActive ? 'No tasks match this workspace/sub-workspace.' : 'No tasks yet.'}
          onCreateIssue={(ctx) => openCreateIssue({ ...filterDefaults, ...defaultsFromColumn(ctx) })}
          // On the right of the board's toolbar (AFIT, 16 Nov 2026), filled in from the filters.
          toolbarExtra={
            <>
              <Button variant="primary" size="sm" onClick={() => openCreateIssue(filterDefaults)}>
                <Plus size={14} /> Create task
              </Button>
              {/* Adding and editing columns, as on a project's own board (AFIT, 20 Nov 2026). */}
              {canChangeColumns && (
                <Button variant="subtle" size="sm" onClick={() => setColumnsOpen(true)}>
                  <Columns3 size={14} /> Columns
                </Button>
              )}
            </>
          }
          onMoveIssue={({ issue, column, beforeId, afterId }) => {
            const statusId = board.resolveStatus(issue, column)
            if (statusId === null) return
            moveIssue.mutate({ key: issue.key, status_id: statusId, before_id: beforeId, after_id: afterId })
          }}
        />
      </div>
    </div>
  )
}
