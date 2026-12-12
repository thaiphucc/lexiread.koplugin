# Thử nghiệm chọn nghĩa theo ngữ cảnh

## English overview

This research branch compares lightweight offline word-sense disambiguation methods for choosing a gloss for an already eligible word. It does not change which words receive hints or enable contextual selection in stable LexiRead. The result is to keep the default gloss: the accuracy improvement in the table below came with harmful replacements and an over-budget memory stress result, with no physical e-reader measurement.

Thresholds were tuned on 70 development occurrences. The final set contained 240 occurrences, including four labeled `missing_sense`; the table reports the remaining 236 after fallback. Blind reviewers and adjudicators were separate AI sessions, not human reviewers. A pilot sentence was discovered in the final set after evaluation, and all raw evidence remains private and unavailable in this public branch. The repository code and tests are public; experimental Lua modules may be included in packages built from this branch, although they are not wired into default hints.

For cosine, the 18 replacements comprised nine wrong-to-right, one right-to-wrong, four changed but still wrong, and four changed from one correct gloss to another. The outcome is a net improvement of eight correct cases, not 18.

## Quyết định

Giữ định nghĩa mặc định. Các scorer WSD chỉ là prototype trên nhánh `experiment/wsd-comparative`, không được tích hợp vào hành vi stable. Thử nghiệm chọn nghĩa cho từ đã đủ điều kiện hiện gợi ý, không thay đổi cách chọn từ; chính sách chọn từ hiện tại được mô tả trong [Automatic Word Wise hints](auto-hints.md).

## Kết quả đã khóa

Tập đánh giá gồm 240 occurrence, trong đó 236 có nhãn rõ và bốn ca thiếu sense candidate. Accuracy dưới đây dùng 236 ca rõ và bao gồm fallback về định nghĩa mặc định.

| Phương pháp | Số ca đúng | Số lần thay gloss | Sai thành đúng | Đúng thành sai |
| --- | ---: | ---: | ---: | ---: |
| Định nghĩa mặc định | 89/236 | 0 | 0 | 0 |
| Simplified Lesk | 93/236 | 4 | 4 | 0 |
| Weighted Lesk, OEWN IDF | 93/236 | 8 | 6 | 2 |
| Weighted Lesk, signature IDF | 89/236 | 0 | 0 | 0 |
| BM25 | 89/236 | 0 | 0 | 0 |
| TF-IDF cosine | 97/236 | 18 | 9 | 1 |
| Collocation | 89/236 | 0 | 0 | 0 |
| POS mềm | 93/236 | 6 | 4 | 0 |

Cosine có 13 lần chọn đúng trong 18 lần thay và tăng ròng tám ca đúng, tương đương 3,39 điểm phần trăm. Hybrid và các ablation được đánh giá trên development; tất cả chọn fallback toàn bộ và hybrid không được chọn cho final. Bảy phương pháp ngoài baseline được so sánh; exact McNemar của cosine là 0,0215 chưa hiệu chỉnh, khoảng 0,1504 sau hiệu chỉnh Bonferroni. Các occurrence còn phụ thuộc theo lemma và sách.

## Giới hạn cần giữ khi đọc kết quả

- Corpus cố ý tập trung vào từ khó và đa nghĩa; accuracy không đại diện cho mọi từ khi đọc sách. Tập mở rộng được hai phiên AI đánh giá độc lập, không phải người đánh giá độc lập.
- Sau final mới phát hiện một câu license trùng pilot ở sách khác, nên final không hoàn toàn untouched. Phân tích hậu nghiệm loại ca đó cho mặc định 88/235 và cosine 96/235, không đổi kết luận.
- Chưa xác nhận độ phủ `rare` hoặc `archaic`. Có bằng chứng hậu nghiệm hạn chế về các cách dùng được một số từ điển gắn nhãn `dated` hoặc `historical`; không đồng nhất các nhãn này.
- Phép stress giữ 12 context dài sau GC đo thêm khoảng 612 KiB cho Weighted và 631 KiB cho cosine, vượt ngân sách 512 KiB; kết quả bao gồm input của harness và chưa tách được chi phí sản phẩm. Chưa đo trên e-reader vật lý, nên không kết luận đạt mục tiêu 2 ms/trang.
- Scorer cosine dùng để chấm final có thứ tự cộng phụ thuộc bảng Lua. Nhánh thử nghiệm có bản sửa sau final, nhưng chưa chấm lại final bằng bản sửa; tác động lên kết quả đã lưu chưa được đo.

## Hạ tầng đánh giá tiếp theo

Nhánh thử nghiệm có pipeline v2 để lấy mẫu các hint đã được vẽ, gán nhãn mù cho từng gloss và so sánh mặc định, fallback theo độ tin cậy và điểm cao nhất trên cùng các occurrence. Các kiểm thử hiện dùng dữ liệu tổng hợp; chưa có kết quả accuracy mới hoặc dataset vài nghìn từ. Không dùng lại final cũ làm holdout độc lập.

Trên KOReader desktop x86-64 với EPUB tổng hợp 430 × 620, probe quan sát 15 hint được vẽ, trích ngữ cảnh cho 12 hint và bỏ qua ba hint vượt giới hạn. Một gloss dài 156 byte không được đặt; hint lân cận vẫn hiện và các hint ban đầu được khôi phục. Đây là quan sát placement, chưa kiểm chứng dispatcher tự fallback hay hiệu năng A/B. Chưa có kết quả mô phỏng ARM đã kiểm chứng hoặc đo trên PPW5/Kobo thật.

Việc thu thập khoảng 3.000 occurrence và mở rộng đến vài nghìn lemma còn phụ thuộc phê duyệt nguồn, quyền sử dụng, chi phí và xác minh model/provider. Nhãn do AI tạo hoặc rà soát không thay thế kiểm chứng độc lập bởi con người.

## Tiếp tục sau

Mã scorer và cấu hình final được khóa tại commit `b69a06a691e756f5f2e0ec2a4fccf54375bbc481`. Các kết quả trên tương ứng commit này, không phải các sửa đổi sau đó. Tham khảo `docs/auto-hints.md` để phân biệt bài toán chọn từ với bài toán chọn nghĩa.

Báo cáo chi tiết, corpus, annotation, cấu hình, kết quả, đường risk/coverage, lệnh chạy và log nằm trong `.lexiread-local/wsd/REPORT.md` và thư mục `.lexiread-local/wsd/` của worktree thử nghiệm. Pilot nằm trong `.lexiread-local/lesk/`. Các thư mục này là dữ liệu cục bộ bị Git bỏ qua; commit hoặc push nhánh không sao lưu chúng. Giữ bản sao riêng an toàn nếu muốn tái lập; không đưa trích đoạn sách, từ điển có bản quyền hoặc dữ liệu riêng vào Git.

Muốn xem xét tích hợp lại, cần một holdout mới không trùng câu pilot hoặc boilerplate, đánh giá độc lập bởi người, và đo bộ nhớ cùng độ trễ trên thiết bị mục tiêu. Không điều chỉnh ngưỡng bằng tập final đã quan sát. Báo cáo cục bộ ghi đầy đủ nguồn dữ liệu, các khác biệt protocol, lệnh và giới hạn bằng chứng.
