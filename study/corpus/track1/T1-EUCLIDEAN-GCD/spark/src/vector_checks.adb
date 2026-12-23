with P_Euclidean_Gcd;
procedure Vector_Checks with SPARK_Mode is
   use P_Euclidean_Gcd;
begin
   pragma Assert (Euclidean_Gcd (48, 18) = 6);
   pragma Assert (Euclidean_Gcd (0, 7) = 7);
   pragma Assert (Euclidean_Gcd (7, 0) = 7);
   pragma Assert (Euclidean_Gcd (0, 0) = 0);
   pragma Assert (Euclidean_Gcd (270, 192) = 6);
   pragma Assert (Euclidean_Gcd (2_147_483_647, 65_535) = 1);
end Vector_Checks;
