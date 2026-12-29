import pandas as pd

a = pd.read_csv("outputspy.csv")      # original sim
b = pd.read_csv("outputspy_new.csv")  # refactored sim

pd.testing.assert_frame_equal(a, b, rtol=1e-9, check_dtype=False)
print("match")