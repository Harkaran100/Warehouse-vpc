#!/bin/zsh -f
set -eu
unsetopt BG_NICE

repository_root=${0:A:h:h}
entry_point="$repository_root/scripts/phase4_qualify_development_evaluation.py"
interpreter=${repository_root}/.venv/bin/python
interpreter_target=${interpreter:A}
safe_failure='{"failure_code":"development-evaluation-qualification-failed","outcome":"FAILED","schema_version":1}'
typeset -i safe_failure_emitted=0

fail_closed() {
  if [[ \
    -n "${timeout_marker:-}" && \
    -e "$timeout_marker" && \
    ${deadline_timer_pid:-0} -gt 0 \
  ]]; then
    trap '' HUP INT TERM
    if (( safe_failure_emitted == 0 )); then
      print -rn -- "$safe_failure"
      safe_failure_emitted=1
    fi
    print -rn -- acknowledged >"$timeout_ack_marker"
    wait "$deadline_timer_pid" 2>/dev/null || true
    exit 1
  fi
  trap - HUP INT TERM 2>/dev/null || true
  if (( safe_failure_emitted == 0 )); then
    print -rn -- "$safe_failure"
    safe_failure_emitted=1
  fi
  exit 1
}

[[ -f "$interpreter_target" && -x "$interpreter_target" && ! -L "$interpreter_target" ]] || fail_closed
interpreter_owner=$(/usr/bin/stat -f %u "$interpreter_target" 2>/dev/null) || fail_closed
interpreter_mode=$(/usr/bin/stat -f %OLp "$interpreter_target" 2>/dev/null) || fail_closed
(( interpreter_owner == EUID && (8#$interpreter_mode & 8#22) == 0 )) || fail_closed
runtime_prefix=${interpreter_target:h:h}
for startup_zip in "$runtime_prefix"/lib/python*.zip(N); do
  fail_closed
done

typeset -i proposal_count=0
typeset -i storage_count=0
typeset -i commit_count=0
typeset storage_volume=''
typeset execution_commit=''
typeset -i index=1
while (( index <= $# )); do
  argument=${argv[index]}
  case "$argument" in
    --inside-network-sandbox)
      fail_closed
      ;;
    --proposal-only)
      (( proposal_count += 1 ))
      ;;
    --storage-volume)
      (( index += 1 ))
      (( index <= $# )) || fail_closed
      storage_volume=${argv[index]}
      (( storage_count += 1 ))
      ;;
    --storage-volume=*)
      storage_volume=${argument#--storage-volume=}
      (( storage_count += 1 ))
      ;;
    --execution-repository-commit)
      (( index += 1 ))
      (( index <= $# )) || fail_closed
      execution_commit=${argv[index]}
      (( commit_count += 1 ))
      ;;
    --execution-repository-commit=*)
      execution_commit=${argument#--execution-repository-commit=}
      (( commit_count += 1 ))
      ;;
  esac
  (( index += 1 ))
done

(( proposal_count <= 1 && storage_count <= 1 && commit_count == 1 )) || fail_closed
[[ ${#execution_commit} == 40 && "$execution_commit" != *[^0-9a-f]* ]] || fail_closed
zmodload zsh/zselect 2>/dev/null || fail_closed
zmodload zsh/system 2>/dev/null || fail_closed

umask 077
deadline_start=$SECONDS
supervisor_directory=$(/usr/bin/mktemp -d /tmp/warehouse-vpc-p4-014a.XXXXXX 2>/dev/null) || fail_closed
supervisor_directory=${supervisor_directory:A}
supervisor_stdout="$supervisor_directory/stdout"
supervisor_stderr="$supervisor_directory/stderr"
anchor_stdout="$supervisor_directory/anchor-stdout"
anchor_stderr="$supervisor_directory/anchor-stderr"
timeout_marker="$supervisor_directory/timeout"
timeout_ack_marker="$supervisor_directory/timeout-ack"
runtime_directory="$supervisor_directory/runtime"
committed_inventory="$supervisor_directory/committed-inventory"
observed_inventory="$supervisor_directory/observed-inventory"
tree_inventory="$supervisor_directory/tree-inventory"
source_inventory="$supervisor_directory/source-inventory"
entry_snapshot="$supervisor_directory/phase4_qualify_development_evaluation.py"
preflight_snapshot="$supervisor_directory/development_evaluation_preflight.py"
entry_object_id_file="$supervisor_directory/entry-object-id"
preflight_object_id_file="$supervisor_directory/preflight-object-id"
project_manifest="$supervisor_directory/project-object-manifest"
project_manifest_object_id_file="$supervisor_directory/project-manifest-object-id"
/bin/mkdir -m 700 "$runtime_directory" 2>/dev/null || fail_closed
child_pid=0
deadline_timer_pid=0
launcher_pid=$sysparams[pid]
watchdog_pid=0
typeset -a watchdog_descendants=()
typeset -A watchdog_process_identities=()

terminate_descendants() {
  local signal_name=$1 parent process_id process_identity observed_identity
  local -i descendant_index
  local -a frontier next_frontier
  frontier=("$launcher_pid")
  while (( ${#frontier} > 0 )); do
    next_frontier=()
    for parent in "${frontier[@]}"; do
      while IFS= read -r process_id; do
        [[ "$process_id" == <-> && "$process_id" != "$watchdog_pid" ]] || continue
        next_frontier+=("$process_id")
        if (( ${watchdog_descendants[(Ie)$process_id]} == 0 )); then
          process_identity=$(/bin/ps -o lstart= -p "$process_id" 2>/dev/null) || continue
          [[ -n "$process_identity" ]] || continue
          watchdog_descendants+=("$process_id")
          watchdog_process_identities[$process_id]=$process_identity
        fi
      done < <(/usr/bin/pgrep -P "$parent" 2>/dev/null || true)
    done
    frontier=("${next_frontier[@]}")
  done
  for (( descendant_index = ${#watchdog_descendants}; descendant_index >= 1; descendant_index -= 1 )); do
    process_id=${watchdog_descendants[descendant_index]}
    if [[ "$signal_name" == KILL ]]; then
      observed_identity=$(/bin/ps -o lstart= -p "$process_id" 2>/dev/null) || continue
      [[ \
        -n "$observed_identity" && \
        "$observed_identity" == "${watchdog_process_identities[$process_id]}" \
      ]] || continue
    fi
    /bin/kill "-$signal_name" "$process_id" >/dev/null 2>&1 || true
  done
}

cleanup() {
  if (( deadline_timer_pid > 0 )) && [[ ! -e "$timeout_marker" ]]; then
    /bin/kill -TERM "$deadline_timer_pid" >/dev/null 2>&1 || true
    wait "$deadline_timer_pid" 2>/dev/null || true
  fi
  (( child_pid > 0 )) && /bin/kill -TERM "$child_pid" >/dev/null 2>&1 || true
  /bin/rm -f \
    "$supervisor_stdout" \
    "$supervisor_stderr" \
    "$anchor_stdout" \
    "$anchor_stderr" \
    "$timeout_marker" \
    "$timeout_ack_marker" \
    "$committed_inventory" \
    "$observed_inventory" \
    "$tree_inventory" \
    "$source_inventory" \
    "$entry_snapshot" \
    "$preflight_snapshot" \
    "$entry_object_id_file" \
    "$preflight_object_id_file" \
    "$project_manifest" \
    "$project_manifest_object_id_file" >/dev/null 2>&1 || true
  /bin/rm -rf "$runtime_directory" 2>/dev/null || true
  /bin/rmdir "$supervisor_directory" 2>/dev/null || true
}
trap cleanup EXIT

terminate_and_fail_closed() {
  trap '' HUP INT TERM
  if [[ -e "$timeout_marker" ]]; then
    fail_closed
  fi
  watchdog_pid=$deadline_timer_pid
  terminate_descendants TERM
  zselect -t 100 || true
  terminate_descendants KILL
  fail_closed
}
trap terminate_and_fail_closed HUP INT TERM

(
  trap - HUP INT TERM
  watchdog_pid=$sysparams[pid]
  if ! zselect -t 89500; then
    print -rn -- timeout >"$timeout_marker"
    terminate_descendants TERM
    /bin/kill -TERM "$launcher_pid" >/dev/null 2>&1 || true
    zselect -t 400 || true
    terminate_descendants KILL
    if [[ ! -e "$timeout_ack_marker" ]]; then
      /bin/kill -KILL "$launcher_pid" >/dev/null 2>&1 || true
    fi
  fi
) &
deadline_timer_pid=$!

anchor_profile='(version 1)(allow default)(deny network*)(deny file-write*)(allow file-write* (literal "/dev/null") (subpath (param "SUPERVISOR_DIRECTORY")))'

anchor_exec() {
  /usr/bin/sandbox-exec \
    -D "SUPERVISOR_DIRECTORY=$supervisor_directory" \
    -p "$anchor_profile" \
    "$@"
}

git_exact() {
  anchor_exec /usr/bin/env -i \
    GIT_CONFIG_GLOBAL=/dev/null \
    GIT_CONFIG_NOSYSTEM=1 \
    GIT_NO_LAZY_FETCH=1 \
    GIT_NO_REPLACE_OBJECTS=1 \
    GIT_OPTIONAL_LOCKS=0 \
    GIT_TERMINAL_PROMPT=0 \
    LANG=C \
    LC_ALL=C \
    PATH=/usr/bin:/bin \
    TMPDIR=/tmp \
    /usr/bin/git \
    -c core.fsmonitor=false \
    -c core.hooksPath=/dev/null \
    -C "$repository_root" "$@"
}

verify_launcher_anchor() {
  local head_commit relative source_path tree_entry metadata mode remainder object_type object_id observed_id
  head_commit=$(git_exact rev-parse --verify HEAD) || return 1
  [[ "$head_commit" == "$execution_commit" ]] || return 1
  git_exact ls-tree -r --full-tree --name-only "$execution_commit" -- \
    pyproject.toml \
    uv.lock \
    scripts/phase4_qualify_development_evaluation.zsh \
    scripts/phase4_qualify_development_evaluation.py \
    src/warehouse_vpc >"$tree_inventory" || return 1
  while IFS= read -r relative; do
    if [[ \
      "$relative" == pyproject.toml || \
      "$relative" == uv.lock || \
      "$relative" == scripts/phase4_qualify_development_evaluation.zsh || \
      "$relative" == scripts/phase4_qualify_development_evaluation.py || \
      ( "$relative" == src/warehouse_vpc/*.py ) \
    ]]; then
      print -r -- "$relative" >>"$committed_inventory"
    fi
  done <"$tree_inventory"
  {
    print -r -- pyproject.toml
    print -r -- uv.lock
    print -r -- scripts/phase4_qualify_development_evaluation.zsh
    print -r -- scripts/phase4_qualify_development_evaluation.py
    anchor_exec /usr/bin/find \
      "$repository_root/src/warehouse_vpc" \
      -type f \
      -name '*.py' \
      -print0 >"$source_inventory" || return 1
    while IFS= read -r -d $'\0' source_path; do
      print -r -- "${source_path#$repository_root/}"
    done <"$source_inventory"
  } >"$observed_inventory" || return 1
  anchor_exec /usr/bin/sort -u -o "$observed_inventory" "$observed_inventory" || return 1
  anchor_exec /usr/bin/sort -u -o "$committed_inventory" "$committed_inventory" || return 1
  anchor_exec /usr/bin/cmp -s "$committed_inventory" "$observed_inventory" || return 1
  while IFS= read -r relative; do
    [[ -n "$relative" && -f "$repository_root/$relative" && ! -L "$repository_root/$relative" ]] || return 1
    tree_entry=$(git_exact ls-tree "$execution_commit" -- "$relative") || return 1
    [[ -n "$tree_entry" && "$tree_entry" == *$'\t'"$relative" ]] || return 1
    metadata=${tree_entry%%$'\t'*}
    mode=${metadata%% *}
    remainder=${metadata#* }
    object_type=${remainder%% *}
    object_id=${remainder##* }
    [[ "$object_type" == blob ]] || return 1
    observed_id=$(git_exact hash-object --no-filters -- "$relative") || return 1
    [[ "$observed_id" == "$object_id" ]] || return 1
    if [[ "$relative" == src/warehouse_vpc/*.py ]]; then
      print -r -- "$relative"$'\t'"$object_id" >>"$project_manifest"
    fi
    if [[ -x "$repository_root/$relative" ]]; then
      [[ "$mode" == 100755 ]] || return 1
    else
      [[ "$mode" == 100644 ]] || return 1
    fi
  done <"$observed_inventory"
  git_exact cat-file blob \
    "${execution_commit}:scripts/phase4_qualify_development_evaluation.py" \
    >"$entry_snapshot" || return 1
  git_exact cat-file blob \
    "${execution_commit}:src/warehouse_vpc/modeling/development_evaluation_preflight.py" \
    >"$preflight_snapshot" || return 1
  git_exact rev-parse \
    "${execution_commit}:scripts/phase4_qualify_development_evaluation.py" \
    >"$entry_object_id_file" || return 1
  git_exact rev-parse \
    "${execution_commit}:src/warehouse_vpc/modeling/development_evaluation_preflight.py" \
    >"$preflight_object_id_file" || return 1
  git_exact hash-object --stdin <"$project_manifest" \
    >"$project_manifest_object_id_file" || return 1
  anchor_exec /bin/chmod 400 \
    "$entry_snapshot" \
    "$preflight_snapshot" \
    "$project_manifest" || return 1
}

(
  trap - HUP INT TERM
  verify_launcher_anchor
) >"$anchor_stdout" 2>"$anchor_stderr" &
child_pid=$!
if wait "$child_pid"; then
  anchor_status=0
else
  anchor_status=$?
fi
child_pid=0
anchor_stdout_size=$(/usr/bin/stat -f %z "$anchor_stdout" 2>/dev/null) || fail_closed
anchor_stderr_size=$(/usr/bin/stat -f %z "$anchor_stderr" 2>/dev/null) || fail_closed
if (( anchor_status != 0 || anchor_stdout_size != 0 || anchor_stderr_size != 0 )) || [[ -e "$timeout_marker" ]]; then
  fail_closed
fi
entry_object_id=$(<"$entry_object_id_file") 2>/dev/null || fail_closed
preflight_object_id=$(<"$preflight_object_id_file") 2>/dev/null || fail_closed
project_manifest_object_id=$(<"$project_manifest_object_id_file") 2>/dev/null || fail_closed
for object_id in "$entry_object_id" "$preflight_object_id" "$project_manifest_object_id"; do
  [[ ${#object_id} == 40 && "$object_id" != *[^0-9a-f]* ]] || fail_closed
done
{ exec 4<"$project_manifest"; } 2>/dev/null || fail_closed
{ exec 5<"$entry_snapshot"; } 2>/dev/null || fail_closed
{ exec 6<"$preflight_snapshot"; } 2>/dev/null || fail_closed
/bin/rm -f "$project_manifest" "$entry_snapshot" "$preflight_snapshot" 2>/dev/null || fail_closed
(( SECONDS - deadline_start < 900 )) || fail_closed

proposal_profile='(version 1)(allow default)(deny network*)(deny file-write*)(allow file-write* (literal "/dev/null") (literal (param "SUPERVISOR_STDOUT")) (literal (param "SUPERVISOR_STDERR")) (subpath (param "RUNTIME_DIRECTORY")))'
execution_profile='(version 1)(allow default)(deny network*)(deny file-read* (subpath (param "WORKSPACE")))(allow file-read-metadata (subpath (param "WORKSPACE")))(allow file-read* (literal (param "P4_013")) (literal (param "P4_014")) (subpath (param "OUTPUT")))(deny file-write*)(allow file-write* (literal "/dev/null") (literal (param "SUPERVISOR_STDOUT")) (literal (param "SUPERVISOR_STDERR")) (subpath (param "RUNTIME_DIRECTORY")) (literal (param "OUTPUT")) (subpath (param "OUTPUT")))'

typeset -a sandbox_parameters
if (( proposal_count == 1 && storage_count == 0 )); then
  sandbox_profile=$proposal_profile
  sandbox_parameters=(-D "REPOSITORY_ROOT=$repository_root")
elif (( proposal_count == 0 && storage_count == 1 )); then
  [[ "$storage_volume" = /* && -d "$storage_volume" && ! -L "$storage_volume" ]] || fail_closed
  storage_volume=${storage_volume:A}
  workspace="$storage_volume/warehouse-vpc-modeling"
  [[ -d "$workspace" && ! -L "$workspace" ]] || fail_closed
  output="$workspace/runs/p4-014a-development-evaluation"
  sandbox_profile=$execution_profile
  sandbox_parameters=(
    -D "REPOSITORY_ROOT=$repository_root"
    -D "WORKSPACE=$workspace"
    -D "P4_013=$workspace/runs/p4-013-final-data-disposition/report-7a6c3a9495a34dacfc14e9db6fd87a01908235733f8915d00bde2fc98012e599.json"
    -D "P4_014=$workspace/runs/p4-014-gates/packet-5961711f49f468dacbc718cfec60dfe0f59d7355cfce0295899d5802e7eaa30d.json"
    -D "OUTPUT=$output"
  )
else
  fail_closed
fi

sandbox_parameters+=(
  -D "SUPERVISOR_STDOUT=$supervisor_stdout"
  -D "SUPERVISOR_STDERR=$supervisor_stderr"
  -D "RUNTIME_DIRECTORY=$runtime_directory"
)

: >"$supervisor_stdout" 2>/dev/null || fail_closed
: >"$supervisor_stderr" 2>/dev/null || fail_closed
{ exec 7>"$supervisor_stdout"; } 2>/dev/null || fail_closed
{ exec 8<"$supervisor_stdout"; } 2>/dev/null || fail_closed
{ exec 9>"$supervisor_stderr"; } 2>/dev/null || fail_closed
{ exec 3<"$supervisor_stderr"; } 2>/dev/null || fail_closed

(
  trap - HUP INT TERM
  limit filesize 131072k
  exec /usr/bin/env -i \
    GIT_CONFIG_COUNT=2 \
    GIT_CONFIG_GLOBAL=/dev/null \
    GIT_CONFIG_KEY_0=core.fsmonitor \
    GIT_CONFIG_KEY_1=core.hooksPath \
    GIT_CONFIG_NOSYSTEM=1 \
    GIT_CONFIG_VALUE_0=false \
    GIT_CONFIG_VALUE_1=/dev/null \
    GIT_OPTIONAL_LOCKS=0 \
    GIT_TERMINAL_PROMPT=0 \
    LANG=C \
    LC_ALL=C \
    PATH=/usr/bin:/bin \
    PYDANTIC_DISABLE_PLUGINS=__all__ \
    WAREHOUSE_VPC_P4_014A_PREFLIGHT_FD=6 \
    WAREHOUSE_VPC_P4_014A_PREFLIGHT_OBJECT_ID="$preflight_object_id" \
    WAREHOUSE_VPC_P4_014A_PROJECT_MANIFEST_FD=4 \
    WAREHOUSE_VPC_P4_014A_PROJECT_MANIFEST_OBJECT_ID="$project_manifest_object_id" \
    WAREHOUSE_VPC_P4_014A_RUNTIME_DIRECTORY="$runtime_directory" \
    WAREHOUSE_VPC_P4_014A_NETWORK_SANDBOX=1 \
    /usr/bin/sandbox-exec "${sandbox_parameters[@]}" -p "$sandbox_profile" \
    "$interpreter_target" \
    -I -S -B \
    -X pycache_prefix=/dev/null/warehouse-vpc-p4-014a-pycache \
    -c 'import hashlib,sys; p=sys.argv[1]; f=sys.argv[2]; e=sys.argv[3]; sys.argv=[f,*sys.argv[4:]]; v=f"{sys.version_info.major}.{sys.version_info.minor}"; s=f"{sys.base_prefix}/lib/python{v}"; sys.path[:]=[s,f"{s}/lib-dynload"]; sys._warehouse_vpc_p4_014a_bootstrap=True; b=open(p,"rb").read(); o=hashlib.sha1(b"blob "+str(len(b)).encode("ascii")+b"\0"+b,usedforsecurity=False).hexdigest(); o==e or sys.exit(1); exec(compile(b,f,"exec"),{"__name__":"__main__","__file__":f,"__builtins__":__builtins__})' \
    /dev/fd/5 "$entry_point" "$entry_object_id" --inside-network-sandbox "$@"
) >&7 2>&9 &
child_pid=$!

if wait "$child_pid"; then
  child_status=0
else
  child_status=$?
fi
child_pid=0

exec 7>&-
exec 9>&-
stdout_size=$(/usr/bin/stat -f %z /dev/fd/8 2>/dev/null) || fail_closed
stderr_size=$(/usr/bin/stat -f %z /dev/fd/3 2>/dev/null) || fail_closed
if ((
  child_status != 0 ||
  stdout_size == 0 ||
  stdout_size > 262144 ||
  stderr_size != 0
)) || [[ -e "$timeout_marker" ]]; then
  fail_closed
fi
/bin/cat <&8 2>/dev/null || fail_closed
