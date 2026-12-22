package Binary_Search with SPARK_Mode is
   type Integer_Array is array (Integer range <>) of Integer;

   function Is_Sorted (Values : Integer_Array) return Boolean is
     (Values'Length <= 1
      or else
        (for all I in Values'First .. Values'Last - 1 =>
           Values (I) <= Values (I + 1)))
     with Ghost,
          Annotate => (GNATprove, Inline_For_Proof);

   function Contains (Values : Integer_Array; Target : Integer) return Boolean is
     (for some I in Values'Range => Values (I) = Target)
     with Ghost,
          Annotate => (GNATprove, Inline_For_Proof);

   function Search (Values : Integer_Array; Target : Integer) return Integer
     with
       Pre  => Values'First = 0
         and then Values'Last < Integer'Last
         and then Is_Sorted (Values), -- SPARK-BS-PRE-SORTED / BS-1
       Post =>
         (Search'Result = -1 or else Search'Result in Values'Range) -- SPARK-BS-POST-BOUNDS / BS-2
         and then (if Search'Result /= -1 then Values (Search'Result) = Target) -- SPARK-BS-POST-FOUND / BS-3
         and then (if Search'Result = -1 then
                     (for all I in Values'Range => Values (I) /= Target))
         and then
           (for all I in Values'Range =>
              (if Values (I) = Target then Search'Result /= -1)) -- SPARK-BS-POST-ABSENT / BS-4
         and then
           (if Values'Length = 1 and then Values (Values'First) = Target
            then Search'Result = Values'First);
end Binary_Search;
