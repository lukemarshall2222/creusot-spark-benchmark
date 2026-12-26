package body P_Bst_Insert with SPARK_Mode is
   function Copy (Root : access constant Node) return Tree_Access is
   begin
      if Root = null then return null;
      else return new Node'(Root.Key, Copy (Root.Left), Copy (Root.Right));
      end if;
   end Copy;
   procedure Insert (Root : in out Tree_Access; Key : Integer) is
   begin
      if Root = null then
         Root := new Node'(Key => Key, Left => null, Right => null);
      else
         Insert (Root.Left, Key); -- SPARK-BI-3 / BI-3: ignores ordering direction.
      end if;
   end Insert;
end P_Bst_Insert;
