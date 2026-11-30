pids() {
  if [ -z "${EXP:-}" ]; then
    echo "ERROR: EXP를 먼저 지정해야 한다."
    return 1
  fi

  if [ -z "${PIDS_ARTIFACT_DIR:-}" ]; then
    echo "ERROR: 팀원 환경 설정을 먼저 불러와야 한다."
    return 1
  fi

  mkdir -p "$PIDS_ARTIFACT_DIR/logs"

  local status
  python -m pidsmaker.main "$@" \
    --featurization.training_split=train \
    --database_host=/mnt/ssd4t/swupbl/postgres-socket \
    --database_port=55432 \
    --database_user=swupbl \
    --database_password="" \
    --artifact_dir="$PIDS_ARTIFACT_DIR" \
    --wandb \
    --project=syndrome-tuning \
    --exp="$EXP" \
    2>&1 | tee "$PIDS_ARTIFACT_DIR/logs/$EXP.log"

  status=${PIPESTATUS[0]}
  return "$status"
}
