package Binary_Search with SPARK_Mode is
   type Integer_Array is array (Integer range <>) of Integer;

   function Is_Sorted (Values : Integer_Array) return Boolean is
     (for all I in Values'Range =>
        (for all J in Values'Range =>
           (if I <= J then Values (I) <= Values (J))))
     with Ghost,
          Annotate => (GNATprove, Inline_For_Proof);

   function Contains (Values : Integer_Array; Target : Integer) return Boolean is
     (for some I in Values'Range => Values (I) = Target)
     with Ghost;

   function Search (Values : Integer_Array; Target : Integer) return Integer
     with
       Pre  => Values'First = 0
         and then Values'Last < Integer'Last
         and then Is_Sorted (Values), -- SPARK-BS-PRE-SORTED / BS-1
       Post =>
         (Search'Result >= -1 and then Search'Result <= Values'Last) -- SPARK-BS-POST-BOUNDS / BS-2
         and then (if Search'Result >= 0 then Values (Search'Result) = Target) -- SPARK-BS-POST-FOUND / BS-3
         and then ((Search'Result = -1) = (not Contains (Values, Target))); -- SPARK-BS-POST-ABSENT / BS-4
end Binary_Search;
