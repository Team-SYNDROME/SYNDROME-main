# SYN-DROME POI 실험 가이드

## 연구 기준
- PIDSMaker 공식 main 기반
- 고정 커밋: 438a05a7c55256f639e5b5945cf4828fe3ee078e
- 데이터셋: CLEARSCOPE_E3
- Seed: 0~4
- 전략 순서: Binary → Top-k → Dynamic

## 실험 흐름
1. 팀원 및 데이터셋 선택
2. 확정된 하이퍼파라미터 입력
3. 실행 잠금 및 SSD/RAM/GPU 자원 검사
4. Binary Seed 0~4 실행
5. 해당 데이터셋 Validation 공통 epoch 선정
6. Validation 기반 K 및 alpha 계산
7. 보정값 확인 및 수동 승인
8. Top-k Seed 0~4 실행
9. Dynamic Seed 0~4 실행
10. 결과 검증, 실행시간 집계, 보고 및 백업

## K 및 alpha 선정
- 해당 데이터셋 Validation 5개 Seed 사용
- 0.5%, 1%, 2%, 5% 후보 비율
- 현재 규칙: 마지막 공통 Validation epoch
- 점수 간격 기반 후보 비교 후 5-Seed 중앙값
- Test 라벨을 파라미터 선정에 사용하지 않음
- 사람의 승인 전 Top-k/Dynamic 실행 차단

## 재개 및 오류
- COMPLETED: 결과 재검증 후 SKIP
- RUNNING/INTERRUPTED/JOB_FAILED:
  자동 삭제·재실행 금지, 산출물 및 로그 검토
- SIGTERM·프로세스 정리 통합 검증 필요

## 실행시간
- Seed별 wall-clock 측정
- 전략별 5-Seed 합계
- 데이터셋별 15개 작업 합계
- 단계별 시간은 확인된 측정값만 사용

## 현재 결과
- 검증된 결과 파일: 15/15
- 성능 지표: 내부 스키마 검증 대기
- 전체 자동 복구: 검증 대기

## 유의사항
- 확인되지 않은 성능 지표를 생성하지 않는다.
- 실제 실험은 pids-poi.py의 명시적 실행 승인으로만 시작한다.
- 다른 팀원의 실험 산출물과 Bug A/B 코드를 수정하지 않는다.
