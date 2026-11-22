from ultralytics import YOLO
import os

# =========================
# 1. 路径配置
# =========================
MODEL_PATH = r"E:\defect_project\cls_runs\yolov8n_cls_ok_crack\weights\best.pt"
DATA_DIR = r"E:\defect_project\cls_dataset"

# 单独准备真实图片做推理测试（可选）
PREDICT_DIR = r"E:\defect_project\predict_images"

# 评估输出目录
PROJECT_DIR = r"E:\defect_project\cls_val_runs"
RUN_NAME = "yolov8n_cls_eval"

# =========================
# 2. 参数
# =========================
IMGSZ = 224
BATCH = 8
DEVICE = 0   # 没有 GPU 就改成 "cpu"

def main():
    if not os.path.exists(MODEL_PATH):
        raise FileNotFoundError(f"模型文件不存在: {MODEL_PATH}")
    if not os.path.exists(DATA_DIR):
        raise FileNotFoundError(f"数据集目录不存在: {DATA_DIR}")

    os.makedirs(PROJECT_DIR, exist_ok=True)

    model = YOLO(MODEL_PATH)

    print("\n===== 1) 测试集评估 =====")
    metrics = model.val(
        data=DATA_DIR,
        split="test",
        imgsz=IMGSZ,
        batch=BATCH,
        device=DEVICE,
        project=PROJECT_DIR,
        name=RUN_NAME,
        exist_ok=True
    )

    print("\n===== 2) 评估结果 =====")
    print(metrics)

    # 如果你有真实图片目录，也可以做推理
    if os.path.exists(PREDICT_DIR):
        print("\n===== 3) 真实图片推理 =====")
        results = model.predict(
            source=PREDICT_DIR,
            imgsz=IMGSZ,
            device=DEVICE,
            save=True,
            conf=0.25,
            project=PROJECT_DIR,
            name="predict",
            exist_ok=True
        )
        print("推理结果已保存到输出目录")
    else:
        print(f"\n未找到真实图片目录，跳过推理：{PREDICT_DIR}")

    print("\n===== 第 8 步完成 =====")

if __name__ == "__main__":
    main()