clc, clear; 

outputspy = readmatrix('outputspy.csv');
outputsmat = readmatrix('outputsmat.csv');
cleaned_py = outputspy(:, 1:21); 
cleaned_mat = outputsmat(:, 1:21); 

tol = 1e-4;

for i = 1:numel(cleaned_py)
    if abs(cleaned_py(i) - cleaned_mat(i)) > tol
        disp("index " + i + ", py " + cleaned_py(i) + ", mat " + cleaned_mat(i));
    end
end
disp("Checks completed successfully."); 
