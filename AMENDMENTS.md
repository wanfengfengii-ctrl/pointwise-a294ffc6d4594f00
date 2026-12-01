# 原单单桌改签

原版仍是材料实测和原副联的出处。复试只改变同一原单的甲桌授权和成品判定。馆务、甲桌和乙桌使用各自的库，副联、原票和改签件继续由课堂人员通过原样 JSON 交接。乙桌原联上所有获准项继续有效。

## 办理接口

| 位置 | 请求 | 输入和回件 |
| --- | --- | --- |
| 馆务 | `POST /amendments` | 输入 `request_id`、`order_id`、`trials` 和 `options`。`trials` 是复试允许对，沿 `/editions` 的对偶格式。`options` 是甲桌替换后允许的搭边号数组。成功返回 `amendment_id`、`order_id` 和交给甲桌的 `packet`。 |
| 甲桌 | `POST /amendments/apply` | 输入原 `packet`。需要交回馆务生效执时，在同一个 `packet` 外带 `evidence`。回件含 `amendment_id`、`order_id`、`policy`、`status` 和本次可交回馆务的 `evidence`。尚无依据时 `evidence` 为 `null`。 |
| 馆务 | `GET /amendments/{amendment_id}` | 返回 `amendment_id`、`order_id`、`policy`、`status` 和馆务已有的 `evidence`，无则为 `null`。 |
| 馆务 | `POST /finish` | 保留 `order_id` 和 `tickets`，可另带 `amendment_evidence`。证据和票可以分开提交。改签单的回件加 `amendment`，字段与查改签相同。未签件返回 `received` 和 `missing`，待核或欠票为 `pending`，已核定失格为 `ineligible`。生效且齐件后可以签成品。已签回件及 `GET /finished/{frame_id}` 带签发时的原票和冻结改签依据。 |

`policy` 使用 `desk` 或 `staff`。改签 `status` 使用 `pending`、`effective`、`ineligible`。`packet` 和 `evidence` 均为发送端完整返回的 JSON 对象，转交时保持原样。原 `/placements` 输入不变，按改签授权压成的票能查出使用的改签号。已成的原票即使后来被承接或判为失格，仍原样复领。

馆务登记时以原冻版核对所有复试项和替换项。每个必练类别至少保留一项，每个替换项都须与乙原联的每个获准项相配。无效改签不会改变原单资格。原单已经签件或已有另一笔成功登记时拒绝另开。改签号、原单和甲联错配返回 409，未知单号返回 404，原请求号改参返回 409。已生效而退用的旧项在未压状态下首次提交返回 409。`GET /options/{order_id}` 在未压时列出当时可以首次实贴的项。拒绝首压不记实贴。

若甲在改签生效前已压，按旧项能否配乙原联的全部获准项判断承接或失格。安全的旧项可以用原票承接，即使该项不在替换名单。已经收到交接件但还不能使用替换授权时，旧新共有项仍可首压，并可按原票承接。证据和票据欠齐时查单只反映已收到的事实，馆务不开成品号。已核失格可继续补收原票，但不签件。串单或冲突的交票和依据不能覆盖已有原件。成功登记、甲桌已办结果及成品均可重开按原号复领。普通单继续使用原回件，旧成品保持原样。

## 样例

`amendment_fixture.issue_example(staff, tag)` 通过原 HTTP 入口创建一张普通原单，并返回原单和待发送的改签请求。它以原校样为底，在甲桌目录增加 7 毫米的 `spare`，类别是 `reinforced`。原单允许甲 `left` 或 `right`、乙 `right`。待送改签的替换项是甲 `left` 和 `spare`，复试只允许甲 `left` 配乙 `right` 及甲 `spare` 配乙 `right`。每组演练使用独立原单和原联。

- 两桌收妥原联后登记改签，把交接件交甲，按公布口径办至生效并送达甲桌。关闭馆务，各开一桌办理。用未压的甲单先试旧 `right`，退回后压 `spare`。乙压原联的 `right`。先交乙票，再交甲票和依据。成品的实际对是 `spare/right`，两张原票可按成品号核对。
- 甲先按原联压 `right`，丢弃回包，再送改签件。甲重开仍可用原提交号取回同一原票。乙照常压 `right`，馆务交齐事实并核回失格后，`received` 记两桌且无成品。
- 甲未压，首次收到改签件并办理后丢弃回包。馆务此时未收任何改签依据。甲可压共有项 `left`，乙照原联压 `right`。仅送两张原票时成品待核。按所公布口径补送原依据，馆务只出一份成品。两桌原执及成品重开后均按原号查回。馆务主办口径还可在交回生效执前试 `spare`，此时不得首压。甲桌独立生效口径可用另一张未压原单确认同一失答时点 `spare` 已可首压。
- 要让乙原联必须保留两项，可把乙 `right` 的类别改为 `standard-2`，将 `standard` 和 `standard-2` 都列为乙的必练类别，并在原试贴补上甲 `right` 配乙 `left`。用上述仅含乙 `right` 的复试请求改签应退回，原联继续有效。要核查安全旧项未列在替换名单的承接，可在原冻版另添甲 `ordinary` 类 `new-left`，改变替换名单为 `new-left` 和 `spare`，复试保留三对 `left/right`、`new-left/right` 和 `spare/right`。甲先用原联压 `left` 时，两票仍可凭改签依据签件。

## 启动与样例检查

三端的长期运行命令沿用 README。运行清单的 API 预览在临时馆务库上启动，`GET /health` 返回 `{"status":"ready"}`。原演示仍通过三个服务分别实跑。`python3 -B amendment_fixture.py verify` 在三份临时库上验证这组输入的原签发、普通压合、分次交票和成品复领，并输出实际授权、探针原单号及复试请求。该命令沿普通业务办理这张原单。
