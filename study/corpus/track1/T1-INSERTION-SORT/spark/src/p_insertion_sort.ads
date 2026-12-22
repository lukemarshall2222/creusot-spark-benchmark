package P_Insertion_Sort with SPARK_Mode is
   type Int_Array is array (Integer range <>) of Integer;
   procedure Reference (Values : in out Int_Array; Parameter : Integer; Result : out Long_Long_Integer)
     with Pre => Values'Length <= 4_096,
          Post => Result in Long_Long_Integer'Range;
end P_Insertion_Sort;
